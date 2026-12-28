import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JsPluginItem } from "../../api/plugins";
import type { HostReads } from "../host";
import { PROTOCOL } from "../protocol";
import type { SystemSample } from "../shim/local";
import { mountBridge, type Bridge } from "./bridge";
import { WORKER_SHIM } from "./shim";
import { WorkerPluginFrame } from "./WorkerPluginFrame";

// The tab of a worker plugin, with a fake bridge: jsdom runs no worker, so the test plays the plugin's side of the wire. The real
// bridge and a real worker run in `e2e/plugins-worker-network.spec.ts`.

const ITEM: JsPluginItem = {
  id: "acme/glance",
  name: "glance",
  title: "Glance",
  version: "1.0.0",
  commit: "abc123",
  entry: "main.js",
  icon: "plugin",
  host_api: 4,
  permissions: ["system.read", "usage.read", "broker.read"],
  connect: [],
  sends: "Nothing leaves the machine.",
  status: "ok",
  error: null,
};

const SAMPLE: SystemSample = { at: "2026-12-16T09:30:00Z", cpu: { percent: 37.5, cores: [30, 45] } };

/** The plugin's side of a fake bridge: what the host sent it, and a way to send the host a message as the worker would. */
interface Plugin {
  text: string;
  received: Record<string, any>[];
  say: (message: object) => void;
  request: (id: number, method: string, params?: unknown) => void;
  closed: boolean;
}

let plugins: Plugin[] = [];
const mount: typeof mountBridge = (_frame, text, onMessage) => {
  const plugin: Plugin = {
    text,
    received: [],
    closed: false,
    say: (message) => act(() => onMessage(message)),
    request: (id, method, params) => act(() => onMessage({ protocol: PROTOCOL, id, method, ...(params === undefined ? {} : { params }) })),
  };
  plugins.push(plugin);
  const bridge: Bridge = {
    send: (message) => plugin.received.push(JSON.parse(JSON.stringify(message))),
    close: () => {
      plugin.closed = true;
    },
  };
  return bridge;
};

const reads = (): HostReads & { local: { system: ReturnType<typeof vi.fn>; usage: ReturnType<typeof vi.fn> } } => ({
  datasets: vi.fn(async () => []),
  history: vi.fn(async () => ({ datetime: [], symbol: [], open: [], high: [], low: [], close: [], volume: [] })),
  local: { system: vi.fn(async () => SAMPLE), usage: vi.fn(async () => ({ rows: [], revision: "r" })) },
  broker: { accounts: vi.fn(async () => []), snapshot: vi.fn(), quote: vi.fn() } as unknown as HostReads["broker"],
});

/** The page around the frame: Retry starts it again with a new key, as `JsPluginPage` does. */
function Tab({ item = ITEM, given = reads(), onRun = vi.fn(), script = "self.vth.hello();", onFrame, onFailed }: { item?: JsPluginItem; given?: HostReads; onRun?: (run: unknown) => void; script?: string; onFrame?: (state: string, hidden: boolean) => void; onFailed?: (message: string) => void }) {
  const [key, setKey] = useState(0);
  return (
    <WorkerPluginFrame
      key={key}
      item={item}
      query="?symbol=AAA&lang=vi"
      onTitle={vi.fn()}
      onRun={onRun}
      onQuery={vi.fn()}
      retryToken={0}
      onRestart={() => setKey((count) => count + 1)}
      reads={given}
      readScript={async () => script}
      mount={mount}
      {...(onFrame ? { onFrame } : {})}
      {...(onFailed ? { onFailed } : {})}
    />
  );
}

const settle = () => act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
async function started(ui: React.ReactElement = <Tab />): Promise<Plugin> {
  render(ui);
  await waitFor(() => expect(plugins.length).toBeGreaterThan(0));
  return plugins.at(-1) as Plugin;
}
const answer = (plugin: Plugin, id: number) => plugin.received.find((message) => message.id === id);

beforeEach(() => {
  plugins = [];
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a worker plugin's tab", () => {
  it("reads the plugin's one script and starts the worker from the shim and that script, and nothing else", async () => {
    const readScript = vi.fn(async () => "self.vth.hello();");
    render(
      <WorkerPluginFrame item={ITEM} query="" onTitle={vi.fn()} onRun={vi.fn()} onQuery={vi.fn()} retryToken={0} onRestart={vi.fn()} readScript={readScript} mount={mount} />,
    );
    await waitFor(() => expect(plugins).toHaveLength(1));
    expect(readScript).toHaveBeenCalledWith("/plugins-static/acme/glance/abc123/main.js");
    expect(plugins[0]?.text).toBe(`${WORKER_SHIM}self.vth.hello();`);
    expect(document.querySelector("iframe")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("an acme worker plugin with system.read draws a Metric and a LineChart from the host's answer", async () => {
    const given = reads();
    const plugin = await started(<Tab given={given} />);
    expect(screen.getByRole("status", { name: "Starting the plugin" })).toBeInTheDocument();
    plugin.request(1, "hello");
    plugin.request(2, "system.sample", { metrics: ["cpu"] });
    await settle();
    expect(answer(plugin, 1)?.result).toMatchObject({ host_api: 4, owner: "acme", runtime: "worker" });
    const cpu = answer(plugin, 2)?.result as SystemSample;
    expect(cpu).toEqual(SAMPLE);
    expect(screen.getByText("Waiting for the first view")).toBeInTheDocument();
    plugin.request(3, "view.render", {
      tree: {
        t: "Stack",
        children: [
          { t: "Metric", props: { label: "CPU load", value: cpu.cpu?.percent, format: { as: "percent", decimals: 1 } } },
          { t: "LineChart", props: { title: "CPU by core", series: [{ name: "cores", values: cpu.cpu?.cores ?? [] }] } },
        ],
      },
    });
    await settle();
    expect(answer(plugin, 3)).toEqual({ protocol: PROTOCOL, id: 3, result: null });
    expect(screen.getByText("CPU load")).toBeInTheDocument();
    expect(screen.getAllByText(/37\.5/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("CPU by core").length).toBeGreaterThan(0);
    expect(given.local?.system).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Runs without a page: can read system, usage and account data and cannot send it anywhere")).toBeInTheDocument();
  });

  it("does not give an acme worker broker.read", async () => {
    const plugin = await started();
    plugin.request(1, "broker.accounts");
    await settle();
    expect(answer(plugin, 1)?.error.code).toBe("PERMISSION");
  });

  it("answers vth.ui.getQuery() with the query of the address", async () => {
    const plugin = await started();
    plugin.request(1, "ui.getQuery");
    await settle();
    expect(answer(plugin, 1)?.result).toEqual({ symbol: "AAA", lang: "vi" });
  });

  it("refuses a tree with an href: the strip names the rule and the place, the last good view stays, nothing is fetched", async () => {
    const fetched = vi.fn();
    vi.stubGlobal("fetch", fetched);
    const plugin = await started();
    plugin.request(1, "hello");
    plugin.request(2, "view.render", { tree: { t: "Text", props: { text: "the good one" } } });
    plugin.request(3, "view.render", { tree: { t: "Text", props: { text: "the bad one", href: "http://x.leak.plg47.test/" } } });
    await settle();
    expect(answer(plugin, 3)?.error.code).toBe("INVALID");
    expect(screen.getByText("The last view was refused. The view before it stays.")).toBeInTheDocument();
    expect(screen.getByText("`href`: no key carries a URL, a style or a class - /props/href")).toBeInTheDocument();
    expect(screen.getByText("the good one")).toBeInTheDocument();
    expect(screen.queryByText("the bad one")).toBeNull();
    expect(document.querySelector("a, [href]")).toBeNull();
    expect(fetched).not.toHaveBeenCalled();
  });

  it("refuses the 11th view in a second", async () => {
    const plugin = await started();
    plugin.request(1, "hello");
    for (let id = 2; id <= 12; id += 1) plugin.request(id, "view.render", { tree: { t: "Text", props: { text: `view ${id}` } } });
    await settle();
    expect(answer(plugin, 12)?.error.code).toBe("RATE_LIMITED");
    expect(screen.getByText("view 11")).toBeInTheDocument();
    expect(screen.getByText("at most 10 views per second - /")).toBeInTheDocument();
  });

  it("sends a control's event to the plugin, and drops an event of a key that is not in the tree", async () => {
    const plugin = await started();
    plugin.request(1, "hello");
    plugin.request(2, "view.render", { tree: { t: "Button", key: "go", props: { label: "Go" } } });
    await settle();
    plugin.received.length = 0;
    fireEvent.click(screen.getByRole("button", { name: "Go" }));
    expect(plugin.received).toEqual([{ protocol: PROTOCOL, event: "view.event", data: { key: "go", value: true } }]);
    expect(screen.getByText("Sending")).toBeInTheDocument();
  });

  it("an infinite loop after hello: no pong, so the worker is ended in 10 s and Retry starts it again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const onRun = vi.fn();
    const plugin = await started(<Tab onRun={onRun} script="self.vth.hello(); for (;;) {}" />);
    plugin.request(1, "hello");
    act(() => vi.advanceTimersByTime(5000));
    expect(plugin.received.filter((message) => message.vth === "ping")).toEqual([{ vth: "ping", n: 1 }]);
    act(() => vi.advanceTimersByTime(4900));
    expect(screen.queryByText("Stopped answering")).toBeNull();
    act(() => vi.advanceTimersByTime(100));
    expect(screen.getByText("Stopped answering")).toBeInTheDocument();
    expect(screen.getByText("The plugin did not answer the host for 10 s, so the host ended its worker.")).toBeInTheDocument();
    expect(plugin.closed).toBe(true);
    // The bridge frame is gone: removing it ends the worker.
    expect(document.querySelector("iframe")).toBeNull();
    expect(onRun).toHaveBeenLastCalledWith({ state: "crashed", detail: null });
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(plugins).toHaveLength(2));
    expect(document.querySelector("iframe")).not.toBeNull();
  });

  it("a worker that answers its pings keeps running", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const plugin = await started();
    plugin.request(1, "hello");
    for (let round = 1; round <= 6; round += 1) {
      act(() => vi.advanceTimersByTime(5000));
      plugin.say({ vth: "pong", n: round });
    }
    expect(screen.queryByText("Stopped answering")).toBeNull();
    expect(plugin.closed).toBe(false);
  });

  it("is crashed when the bridge reports the worker's uncaught error", async () => {
    const plugin = await started();
    plugin.request(1, "hello");
    plugin.say({ vth: "crashed" });
    expect(screen.getByText("The plugin crashed")).toBeInTheDocument();
    expect(screen.getByText("The worker threw an error and the host stopped it.")).toBeInTheDocument();
    expect(plugin.closed).toBe(true);
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("shows the plugin's own error line, as text", async () => {
    const plugin = await started();
    plugin.request(1, "hello");
    plugin.say({ vth: "crashed", message: "Uncaught TypeError: <b>x</b> is undefined" });
    expect(screen.getByText("The worker threw an error and the host stopped it: Uncaught TypeError: <b>x</b> is undefined")).toBeInTheDocument();
  });

  it("tells the tab what its view is at, and greys the frame when it is stale, hidden or stopped", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const onFrame = vi.fn();
    const plugin = await started(<Tab onFrame={onFrame} />);
    const dimmed = () => document.querySelector("[data-dimmed]") !== null;
    expect(onFrame).toHaveBeenLastCalledWith("starting", false);
    plugin.request(1, "hello");
    expect(onFrame).toHaveBeenLastCalledWith("waiting", false);
    plugin.request(2, "view.render", { tree: { t: "Text", props: { text: "good" } } });
    await settle();
    expect(onFrame).toHaveBeenLastCalledWith("ready", false);
    expect(dimmed()).toBe(false);
    expect(screen.getAllByText("The host draws what this plugin sends: no page, no styles, no links")).toHaveLength(1);
    // The line about what it reads stands above the frame, not inside it.
    expect(screen.getByRole("group", { name: "Plugin frame" })).not.toHaveTextContent("Runs without a page");
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    expect(onFrame).toHaveBeenLastCalledWith("ready", true);
    expect(dimmed()).toBe(true);
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    expect(dimmed()).toBe(false);
    for (let round = 1; round <= 9; round += 1) {
      act(() => vi.advanceTimersByTime(5000));
      plugin.say({ vth: "pong", n: round });
    }
    expect(onFrame).toHaveBeenLastCalledWith("stale", false);
    expect(dimmed()).toBe(true);
    plugin.say({ vth: "crashed" });
    expect(onFrame).toHaveBeenLastCalledWith("crashed", false);
    expect(dimmed()).toBe(true);
  });

  it("is crashed by a message of another shape, and by a flood", async () => {
    const one = await started();
    one.say({ vth: "start", vthStart: "fetch('http://x.leak.plg47.test/')" });
    expect(screen.getByText("The plugin crashed")).toBeInTheDocument();
    expect(screen.getByText(/The host dropped a message/)).toBeInTheDocument();
    cleanup();
    plugins = [];
    const two = await started();
    for (let id = 1; id <= 60; id += 1) two.request(id, "ui.getQuery");
    expect(screen.getByText(/more than 50 messages in a second/)).toBeInTheDocument();
    expect(two.closed).toBe(true);
  });

  it("says when it is slow to start, and when no new view came for 40 s", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const plugin = await started();
    act(() => vi.advanceTimersByTime(6000));
    expect(screen.getByText("Still starting")).toBeInTheDocument();
    expect(screen.queryByText("Still working...")).toBeNull();
    plugin.say({ vth: "pong", n: 1 });
    act(() => vi.advanceTimersByTime(4000));
    expect(screen.getByText("Still working...")).toBeInTheDocument();
    plugin.say({ vth: "pong", n: 1 });
    plugin.request(1, "hello");
    plugin.request(2, "view.render", { tree: { t: "Text", props: { text: "old" } } });
    await settle();
    for (let round = 2; round <= 10; round += 1) {
      act(() => vi.advanceTimersByTime(5000));
      plugin.say({ vth: "pong", n: round });
    }
    expect(screen.getByText(/No new view for/)).toBeInTheDocument();
    expect(screen.getByText("old")).toBeInTheDocument();
  });

  it("pauses the plugin's subscriptions while the tab is hidden", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const given = reads();
    const plugin = await started(<Tab given={given} />);
    plugin.request(1, "hello");
    plugin.request(2, "system.subscribe", { metrics: ["cpu"], interval_ms: 1000 });
    await settle();
    const seen = () => plugin.received.filter((message) => message.event === "system").length;
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    const before = seen();
    act(() => vi.advanceTimersByTime(3000));
    await settle();
    expect(seen()).toBe(before);
    expect(screen.getByText("Paused: this tab is hidden")).toBeInTheDocument();
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    await settle();
    expect(seen()).toBeGreaterThan(before);
  });

  it("refuses a script over 1 MB and starts nothing", async () => {
    const onFailed = vi.fn();
    render(<Tab script={"x".repeat(1_000_001)} onFailed={onFailed} />);
    await waitFor(() => expect(onFailed).toHaveBeenCalledExactlyOnceWith("The script is over 1 MB."));
    expect(plugins).toEqual([]);
  });
});

describe("the real bridge in the tab", () => {
  it("replies only to the bridge's window, never to another target", async () => {
    const parentPost = vi.spyOn(window, "postMessage");
    render(
      <WorkerPluginFrame item={ITEM} query="" onTitle={vi.fn()} onRun={vi.fn()} onQuery={vi.fn()} retryToken={0} onRestart={vi.fn()} reads={reads()} readScript={async () => "self.vth.hello();"} />,
    );
    const frame = await waitFor(() => {
      const found = document.querySelector("iframe");
      expect(found?.getAttribute("sandbox")).toBe("allow-scripts");
      return found as HTMLIFrameElement;
    });
    const target = frame.contentWindow as Window;
    const framePost = vi.spyOn(target, "postMessage");
    const from = (data: string) => act(() => window.dispatchEvent(new MessageEvent("message", { data, source: target })));
    from('{"vth":"ready"}');
    expect(framePost.mock.calls[0]?.[0]).toEqual({ vthStart: expect.stringContaining(WORKER_SHIM) });
    from(JSON.stringify({ protocol: PROTOCOL, id: 1, method: "hello" }));
    from(JSON.stringify({ protocol: PROTOCOL, id: 2, method: "system.sample" }));
    await settle();
    const replies = framePost.mock.calls.slice(1).map(([data, origin]) => [JSON.parse(data as string), origin]);
    expect(replies.map(([message]) => message.id)).toEqual([1, 2]);
    expect(replies.every(([, origin]) => origin === "*")).toBe(true);
    // Nothing went to this window, its parent or its top: only the bridge's window.
    expect(parentPost).not.toHaveBeenCalled();
    // A message of the same text from any other source is not the plugin's.
    window.dispatchEvent(new MessageEvent("message", { data: JSON.stringify({ protocol: PROTOCOL, id: 3, method: "hello" }), source: window }));
    await settle();
    expect(framePost.mock.calls).toHaveLength(3);
  });
});
