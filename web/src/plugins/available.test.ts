import { describe, expect, it } from "vitest";
import { pluginsAvailable } from "./available";

describe("where Plugins is offered", () => {
  it("is offered on the PC at 1024 px and wider, in a browser", () => {
    for (const width of [1024, 1280, 1920]) {
      expect(pluginsAvailable({ platform: "pc", width, desktop: false }), String(width)).toBe(true);
    }
  });

  it("is not offered on a phone or a tablet width, in a browser", () => {
    for (const width of [320, 390, 699, 700, 820, 1023]) {
      expect(pluginsAvailable({ platform: "pc", width, desktop: false }), String(width)).toBe(false);
    }
  });

  it("is not offered in the app, at any width", () => {
    for (const width of [390, 820, 1280]) {
      expect(pluginsAvailable({ platform: "app", width, desktop: false }), String(width)).toBe(false);
    }
  });

  it("stays in the desktop app at any window width", () => {
    for (const width of [390, 820, 1280]) {
      expect(pluginsAvailable({ platform: "pc", width, desktop: true }), String(width)).toBe(true);
    }
  });
});
