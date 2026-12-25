import { afterEach, describe, expect, it, vi } from "vitest";
import { jsDatasets, listJsPlugins, pluginsApi, readAsset } from "../../api/plugins";
import { ApiError } from "../../design/contract/common";

// The Plugins page on a plain-http LAN or proxy address (PLG-54): the browser sends no Sec-Fetch-* headers there, so
// the server's read rule (docs/server_access.md) lets a GET of /api/ through only with X-Requested-By. The fake server
// below answers as that rule does for Host `vth.lan`: every read of the page passes with the header, and a read
// without it is refused 403 CROSS_SITE_REQUEST `no_fetch_metadata`.

const refused = {
  error: {
    kind: "CROSS_SITE_REQUEST",
    message: "a read of /api/ needs the header X-Requested-By (any value), or a call to 127.0.0.1 or [::1]",
    details: { reason: "no_fetch_metadata", sec_fetch_site: "" },
  },
};

const answers: Record<string, unknown> = {
  "/api/v1/plugins/catalog?kind=all": { schema: "vt.plugins.catalog.v1", entries: [] },
  "/api/v1/plugins/changes": { schema: "vt.plugins.changes.v1", local: false },
  "/api/v1/plugins/entry?id=equitysi%2Fyahoo-chart&version=1.1.0": { id: "equitysi/yahoo-chart" },
  "/api/v1/plugins/changes/jobs/j1": { state: "running" },
  "/api/v1/plugins-js": { items: [] },
  "/api/v1/plugins-js/equitysi/yahoo-chart/datasets": [],
};

/** The read rule for a plain-http `vth.lan` page: no `Origin` on a GET, no `Sec-Fetch-Site`, a host that is no
 * loopback IP literal. Only a non-empty `X-Requested-By` lets the read through. */
function lanServer() {
  return vi.fn(async (url: string, init: RequestInit = {}) => {
    const headers = new Headers(init.headers);
    expect(headers.has("sec-fetch-site")).toBe(false);
    if ((init.method ?? "GET") === "GET" && url.startsWith("/api/") && (headers.get("x-requested-by") ?? "").trim() === "") {
      return new Response(JSON.stringify(refused), { status: 403, headers: { "content-type": "application/json" } });
    }
    if (url.startsWith("/api/v1/plugins/assets/")) return new Response("png", { headers: { "content-type": "image/png" } });
    return new Response(JSON.stringify(answers[url] ?? null), { status: url in answers ? 200 : 404 });
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the Plugins page on a plain-http LAN address", () => {
  it("reads the catalog with X-Requested-By, and the same read without it is refused 403 CROSS_SITE_REQUEST", async () => {
    const server = lanServer();
    vi.stubGlobal("fetch", server);
    const catalog = await pluginsApi.catalog();
    expect(catalog.schema).toBe("vt.plugins.catalog.v1");
    expect(new Headers(server.mock.calls[0]?.[1]?.headers).get("x-requested-by")).toBe("vth-ui");

    const bare = await fetch("/api/v1/plugins/catalog?kind=all");
    expect(bare.status).toBe(403);
    expect(((await bare.json()) as typeof refused).error).toMatchObject({ kind: "CROSS_SITE_REQUEST", details: { reason: "no_fetch_metadata" } });
  });

  it("sends the header on every read of the page, the detail, the one-click jobs and the JS plugin host", async () => {
    const server = lanServer();
    vi.stubGlobal("fetch", server);
    await expect(pluginsApi.offers()).resolves.toMatchObject({ local: false });
    await expect(pluginsApi.entry("equitysi/yahoo-chart", { version: "1.1.0" })).resolves.toMatchObject({ id: "equitysi/yahoo-chart" });
    await expect(pluginsApi.job("j1")).resolves.toMatchObject({ state: "running" });
    await expect(pluginsApi.installedJs()).resolves.toEqual([]);
    await expect(listJsPlugins()).resolves.toEqual([]);
    await expect(jsDatasets("equitysi/yahoo-chart")).resolves.toEqual([]);
    await expect(readAsset("/api/v1/plugins/assets/github/abc/cover.png")).resolves.toMatchObject({ type: "image/png" });
    for (const [url, init] of server.mock.calls) {
      expect(new Headers(init?.headers).get("x-requested-by"), url).toMatch(/\S/);
    }
  });

  it("keeps the change calls' own headers: X-Requested-By vth-ui and JSON", async () => {
    const server = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify({ confirm_id: "c", expires_at: "", review: {} })));
    vi.stubGlobal("fetch", server);
    await pluginsApi.prepare({ kind: "js", action: "install", name: "equitysi/yahoo-chart" });
    const init = server.mock.calls[0]?.[1];
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("x-requested-by")).toBe("vth-ui");
    expect(new Headers(init?.headers).get("content-type")).toBe("application/json");
  });

  it("makes no picture of an answer that is not a PNG, JPEG or WebP", async () => {
    const svg = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>';
    vi.stubGlobal("fetch", vi.fn(async () => new Response(svg, { headers: { "content-type": "image/svg+xml" } })));
    await expect(readAsset("/api/v1/plugins/assets/github/abc/cover.svg")).rejects.toBeInstanceOf(ApiError);
    vi.stubGlobal("fetch", vi.fn(async () => new Response("png", { headers: { "content-type": "image/webp; x=1" } })));
    await expect(readAsset("/api/v1/plugins/assets/github/abc/cover.webp")).resolves.toMatchObject({ type: "image/webp" });
  });

  it("shows a refused read as the server's kind and message", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(refused), { status: 403 })));
    const error = await pluginsApi.catalog().catch((thrown: unknown) => thrown);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).view).toMatchObject({ code: "CROSS_SITE_REQUEST" });
  });
});
