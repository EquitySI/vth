import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import { GUARD, buildDocument, inside, policy, scriptPolicy } from "./document";

const BASE = "/plugins-static/demo/folder/";
const files: Record<string, string> = {
  [`${BASE}index.html`]:
    '<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="default-src *"><link rel="stylesheet" href="app.css"><link rel="icon" href="favicon.png"></head>' +
    '<body><img src="logo.png"><img src="https://tracker.example/p.png"><script src="lib/app.js"></script><script src="../other/x.js"></script><script src="https://cdn.example/x.js"></script></body></html>',
  [`${BASE}app.css`]: "body{color:red}",
  [`${BASE}lib/app.js`]: 'document.title="</script><b>"',
};

const source = (connect: string[], query = "") => ({
  base: BASE,
  entry: "index.html",
  connect,
  query,
  text: async (url: string) => files[url] ?? Promise.reject(new Error(`no ${url}`)),
  data: async (url: string) => `data:image/png;base64,${url.length}`,
});

describe("policy", () => {
  it("holds the manifest origins in connect-src and nothing from the page", () => {
    expect(policy(["wss://a.example.com", "https://b.example.com"])).toBe(
      "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src wss://a.example.com https://b.example.com; base-uri 'none'; form-action 'none'",
    );
    expect(policy([])).toContain("connect-src 'none';");
  });
});

describe("inside", () => {
  it("keeps a path in the plugin folder and refuses anything else", () => {
    expect(inside(BASE, `${BASE}index.html`, "lib/app.js")).toBe(`${BASE}lib/app.js`);
    expect(inside(BASE, `${BASE}ui/index.html`, "../app.css")).toBe(`${BASE}app.css`);
    for (const bad of ["../other/x.js", "/api/v1/cli", "https://cdn.example/x.js", "//cdn.example/x.js", "javascript:alert(1)", ""]) {
      expect(inside(BASE, `${BASE}index.html`, bad)).toBeNull();
    }
  });
});

describe("buildDocument", () => {
  it("inlines scripts, styles and images, drops everything it cannot hold and starts with the policy", async () => {
    const html = await buildDocument(source(["wss://stream.example.com"], "?view=a"));
    const doc = new DOMParser().parseFromString(html, "text/html");
    const metas = doc.querySelectorAll("meta[http-equiv]");
    expect(metas).toHaveLength(3);
    expect(metas[0]?.getAttribute("content")).toBe(policy(["wss://stream.example.com"]));
    expect(metas[1]?.getAttribute("content")).toMatch(/^script-src 'sha256-/);
    expect(doc.head.firstElementChild).toBe(metas[0]);
    expect(metas[0]?.nextElementSibling).toBe(metas[1]);
    // DNS prefetch is off before any element of the plugin, and the plugin's own http-equiv tags are gone.
    expect(metas[1]?.nextElementSibling).toBe(metas[2]);
    expect(metas[2]?.getAttribute("http-equiv")).toBe("x-dns-prefetch-control");
    expect(metas[2]?.getAttribute("content")).toBe("off");
    expect(doc.querySelector("[src]:not(img)")).toBeNull();
    expect(doc.querySelector("link")).toBeNull();
    expect(doc.querySelector("style")?.textContent).toBe("body{color:red}");
    const imgs = Array.from(doc.querySelectorAll("img")).map((img) => img.getAttribute("src"));
    expect(imgs[0]).toMatch(/^data:image\/png;base64,/);
    expect(imgs[1]).toBeNull();
    const scripts = Array.from(doc.querySelectorAll("script")).map((script) => script.textContent ?? "");
    expect(scripts[0]).toBe(`${GUARD}window.vthQuery="?view=a";`);
    expect(scripts).toHaveLength(2);
    expect(scripts[1]).toBe(`${GUARD}document.title="<\\/script><b>"`);
  });
  it("cannot be closed by a query", async () => {
    const html = await buildDocument(source([], '?x="</script><script>alert(1)</script>'));
    const doc = new DOMParser().parseFromString(html, "text/html");
    expect(doc.querySelectorAll("script").length).toBe(2);
    expect(doc.querySelector("script")?.textContent).toContain("\\u003c/script>");
  });
  it("allows by hash exactly the scripts that run, each starting with the guard, and drops address lists", async () => {
    const page =
      '<!doctype html><html><head><script type="importmap">{"imports":{"x":"https://cdn.example/x.js"}}</script>' +
      '<script type="speculationrules">{"prefetch":[{"source":"list","urls":["https://example.org/"]}]}</script>' +
      '<script type="text/x-template" id="row"><li>{{name}}</li></script></head>' +
      '<body onload="go()"><script type="module">import("./x.js")</script><script>var a = 1;\r\nvar b = "é";</script></body></html>';
    const html = await buildDocument({ ...source([]), text: async (url: string) => (url.endsWith("index.html") ? page : Promise.reject(new Error(url))) });
    const doc = new DOMParser().parseFromString(html, "text/html");
    expect(doc.querySelector('script[type="importmap"], script[type="speculationrules"]')).toBeNull();
    // A data block never runs: it keeps its text and gets no hash.
    expect(doc.getElementById("row")?.textContent).toBe("<li>{{name}}</li>");
    const running = Array.from(doc.querySelectorAll("script")).filter((script) => script.id !== "row");
    expect(running).toHaveLength(3);
    const hashes = running.map((script) => {
      expect(script.textContent?.startsWith(GUARD)).toBe(true);
      return createHash("sha256").update(script.textContent ?? "", "utf8").digest("base64");
    });
    const metas = doc.querySelectorAll("meta[http-equiv]");
    expect(metas[1]?.getAttribute("content")).toBe(scriptPolicy(hashes));
    // The handler attribute is kept but runs nowhere: the hash policy has no 'unsafe-inline' or 'unsafe-hashes'.
    expect(metas[1]?.getAttribute("content")).not.toContain("unsafe");
  });
});

describe("GUARD", () => {
  const run = (window: object) => new Function("globalThis", GUARD)(window);
  it("removes every WebRTC interface from the window it runs in and nothing else", () => {
    const window: Record<string, unknown> = { RTCPeerConnection: 1, webkitRTCPeerConnection: 2, RTCDataChannel: 3, RTCIceCandidate: 4, fetch: 5 };
    run(window);
    expect(Object.keys(window)).toEqual(["fetch"]);
  });
  it("stops the script when an interface cannot be removed", () => {
    const window = {};
    Object.defineProperty(window, "RTCPeerConnection", { value: 1, configurable: false });
    expect(() => run(window)).toThrow("WebRTC is not available to a plugin");
  });
});

describe("scriptPolicy", () => {
  it("lists the hashes, and allows no script without one", () => {
    expect(scriptPolicy(["a=", "b="])).toBe("script-src 'sha256-a=' 'sha256-b='");
    expect(scriptPolicy([])).toBe("script-src 'none'");
  });
  it("fails when a file of the plugin is missing", async () => {
    await expect(buildDocument({ ...source([]), text: async () => Promise.reject(new Error("missing")) })).rejects.toThrow("missing");
  });
});
