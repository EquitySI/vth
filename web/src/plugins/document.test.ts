import { describe, expect, it } from "vitest";
import { buildDocument, inside, policy } from "./document";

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
    expect(metas).toHaveLength(1);
    expect(metas[0]?.getAttribute("content")).toBe(policy(["wss://stream.example.com"]));
    expect(doc.head.firstElementChild).toBe(metas[0]);
    expect(doc.querySelector("[src]:not(img)")).toBeNull();
    expect(doc.querySelector("link")).toBeNull();
    expect(doc.querySelector("style")?.textContent).toBe("body{color:red}");
    const imgs = Array.from(doc.querySelectorAll("img")).map((img) => img.getAttribute("src"));
    expect(imgs[0]).toMatch(/^data:image\/png;base64,/);
    expect(imgs[1]).toBeNull();
    const scripts = Array.from(doc.querySelectorAll("script")).map((script) => script.textContent ?? "");
    expect(scripts[0]).toBe('window.vthQuery="?view=a";');
    expect(scripts).toHaveLength(2);
    expect(scripts[1]).toContain('document.title="<\\/script><b>"');
  });
  it("cannot be closed by a query", async () => {
    const html = await buildDocument(source([], '?x="</script><script>alert(1)</script>'));
    const doc = new DOMParser().parseFromString(html, "text/html");
    expect(doc.querySelectorAll("script").length).toBe(2);
    expect(doc.querySelector("script")?.textContent).toContain("\\u003c/script>");
  });
  it("fails when a file of the plugin is missing", async () => {
    await expect(buildDocument({ ...source([]), text: async () => Promise.reject(new Error("missing")) })).rejects.toThrow("missing");
  });
});
