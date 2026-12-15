import { afterEach, describe, expect, it, vi } from "vitest";
import { pluginsAvailable, touchOnlyDevice } from "./available";

describe("where Plugins is offered", () => {
  it("is offered on the PC at 1024 px and wider, in a browser", () => {
    for (const width of [1024, 1280, 1920]) {
      expect(pluginsAvailable({ platform: "pc", width, desktop: false, touchOnly: false }), String(width)).toBe(true);
    }
  });

  it("is not offered on a phone or a tablet width, in a browser", () => {
    for (const width of [320, 390, 699, 700, 820, 1023]) {
      expect(pluginsAvailable({ platform: "pc", width, desktop: false, touchOnly: false }), String(width)).toBe(false);
    }
  });

  it("is not offered in the app, at any width", () => {
    for (const width of [390, 820, 1280]) {
      expect(pluginsAvailable({ platform: "app", width, desktop: false, touchOnly: false }), String(width)).toBe(false);
    }
  });

  it("stays in the desktop app at any window width", () => {
    for (const width of [390, 820, 1280]) {
      expect(pluginsAvailable({ platform: "pc", width, desktop: true, touchOnly: false }), String(width)).toBe(true);
    }
  });

  it("is not offered on a touch-only device, however wide (an iPad at 1 024 px, a tablet in landscape)", () => {
    for (const width of [390, 820, 1024, 1366]) {
      expect(pluginsAvailable({ platform: "pc", width, desktop: false, touchOnly: true }), String(width)).toBe(false);
    }
  });

  it("stays on a PC with a fine pointer at 1 024 px, touch screen or not", () => {
    expect(pluginsAvailable({ platform: "pc", width: 1024, desktop: false, touchOnly: false })).toBe(true);
  });
});

describe("a touch-only device", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const media = (matching: string[]) =>
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: matching.includes(query), media: query, addEventListener: () => undefined, removeEventListener: () => undefined }));

  it("is a coarse primary pointer with no fine pointer and no hover", () => {
    media(["(pointer: coarse)", "(any-pointer: coarse)"]);
    expect(touchOnlyDevice()).toBe(true);
  });

  it("is not a PC with a touch screen and a mouse, nor a mouse alone", () => {
    media(["(pointer: coarse)", "(any-pointer: coarse)", "(any-pointer: fine)", "(any-hover: hover)"]);
    expect(touchOnlyDevice()).toBe(false);
    media(["(pointer: fine)", "(any-pointer: fine)", "(hover: hover)", "(any-hover: hover)"]);
    expect(touchOnlyDevice()).toBe(false);
  });

  it("is not assumed where the browser cannot tell", () => {
    vi.stubGlobal("matchMedia", undefined);
    expect(touchOnlyDevice()).toBe(false);
  });
});
