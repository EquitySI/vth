import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import indexHtml from "../index.html?raw";
import { BOOT_WORDS, stylesheetLink, stylesheetReady } from "../src/boot";
import { themes } from "../src/design/tokens/tokens";

// The first load (Spec 16 section 17.6, D-135): the placeholder of index.html, and the wait for the stylesheet.

const page = new DOMParser().parseFromString(indexHtml, "text/html");
const inlineScripts = [...page.querySelectorAll("script:not([src])")].map((script) => script.textContent ?? "");

function mountPlaceholder() {
  document.head.innerHTML = "";
  document.body.innerHTML = `<div id="root">${page.getElementById("boot")?.outerHTML ?? ""}</div>`;
}

const link = (rel: string) => {
  const element = document.createElement("link");
  element.rel = rel;
  element.href = "/assets/app.css";
  element.setAttribute("data-app-css", "");
  document.head.append(element);
  return element;
};

describe("index.html", () => {
  it("says the same words as src/boot.ts, in both languages", () => {
    const script = inlineScripts.join("\n");
    for (const words of Object.values(BOOT_WORDS)) {
      for (const word of Object.values(words)) expect(script, word).toContain(JSON.stringify(word));
    }
  });

  it("draws its shapes in the design's colours of both themes", () => {
    const style = page.querySelector("style")?.textContent ?? "";
    for (const [name, theme] of Object.entries(themes)) {
      for (const colour of [theme.bg.canvas, theme.bg.sidebar, theme.bg.hover, theme.border.default, theme.text.default]) {
        expect(style, `${name} ${colour}`).toContain(colour);
      }
    }
  });

  it("has no on... attribute, no style attribute and no stylesheet link", () => {
    expect(page.querySelector("link[rel=stylesheet]")).toBeNull();
    for (const element of page.querySelectorAll("*")) {
      expect(element.hasAttribute("style")).toBe(false);
      expect(element.getAttributeNames().filter((name) => name.startsWith("on"))).toEqual([]);
    }
  });

  it("names the product and holds the shell's shape", () => {
    expect(page.title).toBe("Vector Trading Harness");
    expect(page.querySelector("#boot .side")).not.toBeNull();
    expect(page.querySelector("#boot .top")).not.toBeNull();
  });
});

describe("the stylesheet wait", () => {
  beforeEach(() => {
    document.head.innerHTML = "";
  });

  it("finds the link the build made", () => {
    expect(stylesheetLink()).toBeNull();
    const made = link("preload");
    expect(stylesheetLink()).toBe(made);
  });

  it("resolves at once when the page has no such link", async () => {
    await expect(stylesheetReady(null)).resolves.toBeUndefined();
  });

  it("resolves when the sheet loads, after turning the preload into a stylesheet", async () => {
    const made = link("preload");
    let settled = false;
    const waiting = stylesheetReady(made).then(() => {
      settled = true;
    });
    expect(made.rel).toBe("stylesheet");
    await Promise.resolve();
    expect(settled).toBe(false);
    made.dispatchEvent(new Event("load"));
    await waiting;
    expect(settled).toBe(true);
  });

  it("does not resolve when the sheet cannot be loaded", async () => {
    const made = link("preload");
    let settled = false;
    void stylesheetReady(made).then(() => {
      settled = true;
    });
    made.dispatchEvent(new Event("error"));
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(settled).toBe(false);
  });
});

describe("the placeholder's script", () => {
  const run = () => new Function(inlineScripts[0] ?? "")();

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    mountPlaceholder();
  });

  afterEach(() => {
    vi.useRealTimers();
    document.documentElement.removeAttribute("data-theme");
  });

  it("says the app did not load, with Reload, when the stylesheet is refused", () => {
    run();
    link("preload").dispatchEvent(new Event("error"));
    vi.advanceTimersByTime(1);
    const note = document.getElementById("boot-note");
    expect(note?.getAttribute("role")).toBe("alert");
    expect(note?.textContent).toContain("The app did not load");
    expect(note?.querySelector("button")?.textContent).toBe("Reload");
    expect(document.getElementById("boot")?.childElementCount).toBe(0);
  });

  it("says it in Vietnamese when that language was kept", () => {
    localStorage.setItem("vt-locale", "vi");
    run();
    link("preload").dispatchEvent(new Event("error"));
    vi.advanceTimersByTime(1);
    expect(document.getElementById("boot-note")?.textContent).toContain("Ứng dụng không tải được");
  });

  it("keeps quiet when the app has drawn by the time the error is looked at", () => {
    run();
    link("preload").dispatchEvent(new Event("error"));
    document.getElementById("root")!.innerHTML = "<main>the app</main>";
    vi.advanceTimersByTime(1);
    expect(document.getElementById("boot-note")).toBeNull();
  });

  it("says it is still loading after fifteen seconds, and applies the kept theme", () => {
    localStorage.setItem("vt-theme", "dark");
    run();
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    vi.advanceTimersByTime(15000);
    expect(document.getElementById("boot-note")?.getAttribute("role")).toBe("status");
    expect(document.getElementById("boot-note")?.textContent).toContain("Still loading");
  });
});
