import {
  BROKER_METHODS,
  LOCAL_METHODS,
  OFFICIAL_OWNER,
  PROTOCOL,
  RateLimit,
  VIEW_EVENT,
  VIEW_METHODS,
  VIEW_RENDER_PER_SECOND,
  WORKER_HOST_API,
  checkMarketWords,
  checkRequest,
  checkViewEvent,
  grantsLocalData,
  viewControls,
  viewEventMessage,
  type Request,
} from "./protocol";
import { VIEW_CAPS } from "./viewSchema";

const call = (method: string, params?: unknown, id = 7) => ({ protocol: PROTOCOL, id, method, ...(params === undefined ? {} : { params }) });
const TREE = {
  t: "Stack",
  children: [
    { t: "Metric", props: { label: "CPU", value: 12.5, format: { as: "percent" } } },
    { t: "Button", key: "refresh", props: { label: "Refresh" } },
    { t: "Toggle", key: "live", props: { label: "Live", value: true } },
    { t: "Select", key: "by", props: { label: "By", value: "day", options: [{ value: "day", label: "Day" }, { value: "model", label: "Model" }] } },
    { t: "Button", key: "off", props: { label: "Off", disabled: true } },
  ],
};

describe("host API 1 to 3 are unchanged", () => {
  it("a view method is an unknown method without host API 4", () => {
    for (const method of VIEW_METHODS) {
      for (const options of [undefined, {}, { hostApi: 1 }, { hostApi: 2 }, { hostApi: 3 }]) {
        expect(checkRequest(call(method, method === "view.render" ? { tree: TREE } : undefined), options)).toEqual({ ok: false, id: 7, message: "unknown method" });
      }
    }
  });

  it("the nineteen methods still check as before, with or without host API 4", () => {
    expect(LOCAL_METHODS).toHaveLength(6);
    expect(BROKER_METHODS).toHaveLength(5);
    for (const options of [undefined, { hostApi: WORKER_HOST_API }]) {
      expect(checkRequest(call("hello"), options)).toEqual({ ok: true, request: { id: 7, method: "hello" } });
      expect(checkRequest(call("market.history", { dataset: "x//y" }), options)).toMatchObject({ ok: false, message: "market.history: dataset is not a dataset id" });
      expect(checkRequest(call("system.sample"), options)).toEqual({ ok: true, request: { id: 7, method: "system.sample", params: {} } });
      expect(checkRequest(call("broker.accounts"), options)).toEqual({ ok: true, request: { id: 7, method: "broker.accounts" } });
      expect(checkRequest(call("ui.setQuery", { params: { tab: "cpu" } }), options)).toMatchObject({ ok: true });
      expect(checkRequest(call("nope"), options)).toEqual({ ok: false, id: 7, message: "unknown method" });
    }
  });
});

describe("host API 4: vth.view.render and vth.ui.getQuery", () => {
  const worker = { hostApi: WORKER_HOST_API };

  it("accepts a tree the schema accepts", () => {
    expect(checkRequest(call("view.render", { tree: TREE }), worker)).toEqual({ ok: true, request: { id: 7, method: "view.render", params: { tree: TREE } } });
  });

  it("refuses a tree with a URL-bearing key, an unknown component or a cap over, naming the rule and the place", () => {
    const href = { t: "Text", props: { text: "x", href: "http://x.leak.plg50.test/" } };
    expect(checkRequest(call("view.render", { tree: href }), worker)).toMatchObject({ ok: false, id: 7, message: expect.stringMatching(/^view\.render: url-prop at \/props\/href: /) });
    expect(checkRequest(call("view.render", { tree: { t: "Iframe" } }), worker)).toMatchObject({ ok: false, message: expect.stringMatching(/^view\.render: component at \/t: /) });
    const long = { t: "Sparkline", props: { label: "x", values: Array.from({ length: VIEW_CAPS.points + 1 }, () => 1) } };
    expect(checkRequest(call("view.render", { tree: long }), worker)).toMatchObject({ ok: false, message: expect.stringMatching(/^view\.render: points at \/props\/values: /) });
  });

  it("refuses a render without a tree or with another field", () => {
    for (const params of [undefined, {}, { tree: TREE, style: "x" }, [TREE], "tree"]) {
      expect(checkRequest(call("view.render", params), worker)).toEqual({ ok: false, id: 7, message: "view.render: params is {tree}" });
    }
  });

  it("ui.getQuery takes no params", () => {
    expect(checkRequest(call("ui.getQuery"), worker)).toEqual({ ok: true, request: { id: 7, method: "ui.getQuery" } });
    expect(checkRequest(call("ui.getQuery", {}), worker)).toEqual({ ok: true, request: { id: 7, method: "ui.getQuery" } });
    expect(checkRequest(call("ui.getQuery", { key: "x" }), worker)).toEqual({ ok: false, id: 7, message: "ui.getQuery takes no params" });
  });

  it("a view update is at most 10 per second", () => {
    expect(VIEW_RENDER_PER_SECOND).toBe(10);
    const limit = new RateLimit(VIEW_RENDER_PER_SECOND, 1000);
    const taken = Array.from({ length: 11 }, (_, index) => limit.take(1000 + index));
    expect(taken.filter(Boolean)).toHaveLength(10);
    expect(limit.take(2000)).toBe(true);
  });
});

describe("view.event", () => {
  const controls = viewControls(TREE);

  it("passes a key of the last accepted tree with a value its control can send", () => {
    expect(checkViewEvent({ key: "refresh", value: true }, controls)).toEqual({ key: "refresh", value: true });
    expect(checkViewEvent({ key: "live", value: false }, controls)).toEqual({ key: "live", value: false });
    expect(checkViewEvent({ key: "by", value: "model" }, controls)).toEqual({ key: "by", value: "model" });
    expect(viewEventMessage({ key: "by", value: "model" })).toEqual({ protocol: PROTOCOL, event: VIEW_EVENT, data: { key: "by", value: "model" } });
  });

  it("drops a key that is not in the tree, a disabled control, a value the control cannot send or another field", () => {
    for (const event of [
      { key: "gone", value: true },
      { key: "off", value: true },
      { key: "refresh", value: false },
      { key: "refresh", value: "true" },
      { key: "live", value: "on" },
      { key: "by", value: "http://x.leak.plg50.test/" },
      { key: "by", value: true },
      { key: "by", value: "model", extra: 1 },
      { key: 1, value: true },
      null,
      "refresh",
    ]) {
      expect(checkViewEvent(event, controls)).toBeNull();
    }
    expect(checkViewEvent({ key: "refresh", value: true }, viewControls({ t: "Text", props: { text: "x" } }))).toBeNull();
  });
});

describe("who gets local and account data", () => {
  it("system.read and usage.read: the official owner, or a worker plugin of any owner", () => {
    for (const permission of ["system.read", "usage.read"] as const) {
      expect(grantsLocalData(OFFICIAL_OWNER, "iframe", permission)).toBe(true);
      expect(grantsLocalData(OFFICIAL_OWNER, "worker", permission)).toBe(true);
      expect(grantsLocalData("acme", "worker", permission)).toBe(true);
      expect(grantsLocalData("acme", "iframe", permission)).toBe(false);
    }
  });

  it("broker.read: the official owner only, for any runtime", () => {
    expect(grantsLocalData(OFFICIAL_OWNER, "iframe", "broker.read")).toBe(true);
    expect(grantsLocalData(OFFICIAL_OWNER, "worker", "broker.read")).toBe(true);
    expect(grantsLocalData("acme", "worker", "broker.read")).toBe(false);
    expect(grantsLocalData("acme", "iframe", "broker.read")).toBe(false);
  });

  it("an owner that only looks like the official one is another owner", () => {
    for (const owner of ["EquitySI", "equitysі", "equitysi ", " equitysi", "vth"]) expect(grantsLocalData(owner, "iframe", "system.read")).toBe(false);
  });
});

describe("the closed vocabulary of market.history and market.subscribe", () => {
  const datasets = [{ id: "sample_panel", symbols: ["BTCUSDT", "ETHUSDT"] }];
  const request = (method: "market.history" | "market.subscribe", params: Record<string, unknown>) => checkRequest(call(method, params));
  const words = (checked: ReturnType<typeof checkRequest>) => (checked.ok ? checkMarketWords(checked.request, datasets) : checked.message);

  it("lets a dataset and symbols that market.datasets lists through", () => {
    expect(words(request("market.history", { dataset: "sample_panel", symbols: ["BTCUSDT"] }))).toBeNull();
    expect(words(request("market.history", { dataset: "sample_panel" }))).toBeNull();
    expect(words(request("market.subscribe", { dataset: "sample_panel", symbols: ["ETHUSDT", "BTCUSDT"] }))).toBeNull();
  });

  it("refuses every other name before any read", () => {
    const leaks = ["x.leak.plg50.test", "http://x.leak.plg50.test/", "//x.leak.plg50.test", "a/../b", "..", "s3://x.leak.plg50.test/k", "file:///etc/passwd", "sample_panel\n"];
    for (const name of leaks) {
      for (const method of ["market.history", "market.subscribe"] as const) {
        expect(words(request(method, { dataset: name, symbols: ["BTCUSDT"] }))).not.toBeNull();
        expect(words(request(method, { dataset: "sample_panel", symbols: [name] }))).not.toBeNull();
      }
    }
  });

  it("says nothing about a request that is not a market read", () => {
    const hello: Request = { id: 1, method: "hello" };
    expect(checkMarketWords(hello, datasets)).toBeNull();
  });
});
