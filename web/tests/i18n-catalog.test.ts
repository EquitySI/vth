import { act, cleanup, render, screen } from "@testing-library/react";
import { createElement, type ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { Button } from "../src/design/primitives";
import { I18nBridge, translate } from "../src/i18n";
import { jsx } from "../src/i18n/jsx-runtime";
import { areas, designAreas, pageAreas, vi as catalog } from "../src/i18n/vi";
import { I18nProvider, LOCALE_KEY, useI18n, type Locale } from "../src/lib/i18n";
import { vi as pageWords } from "../src/locales/vi";

// The design's English-keyed catalogs follow the language the person chose (`vt-locale`, `useI18n().locale`).

const PAGE_AREAS = [
  "agents", "alerts", "alphas", "books", "bots", "chat", "datasets", "devices", "home", "markets", "paper", "plugins", "profiles", "research", "runs",
  "schedules", "settings", "strategies", "trading", "workers", "workspace",
];

// The design's catalogs (vi/design/), one per area of the design (UX-08c added the twenty the app did not have).
const DESIGN_AREAS = [
  "agents", "alpha", "alphaSetup", "bots", "catalogdetail", "chat", "codemethod", "common", "communitylist", "connectors", "data", "dnse",
  "essentials", "home", "install", "jsplugins", "marketplace", "optimize", "plugintab", "pluginview", "pluginviewdata", "research", "runs", "runslot",
  "schedules", "shell", "strategies", "strategiesf", "system", "trading", "tutorial",
];

function renderIn(locale: Locale, ui: ReactElement) {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(
    createElement(I18nProvider, null, createElement(I18nBridge, null, ui)),
  );
}

function Chooser({ onReady }: { onReady: (set: (locale: Locale) => void) => void }) {
  onReady(useI18n().setLocale);
  return null;
}

function Said() {
  // A text of the pages that keep `t(key)`: already Vietnamese when it reaches the factory.
  return jsx("p", { children: useI18n().t("alphas.sub") });
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(cleanup);

describe("the catalogs", () => {
  it("hold the design's words and one file for each later area (empty until its package fills it), merged by vi/index.ts", () => {
    expect(Object.keys(pageAreas).sort()).toEqual([...PAGE_AREAS].sort());
    // The workspace file holds the words of the shell and the palette that the design's catalog lacks (NEXT-31), the devices
    // and settings files those of their screens (NEXT-40), the schedules file those of the schedules screens (ORG-18), the
    // datasets file those of the list and its dialogs (NEXT-41), the home file those of Home and Generate examples (NEXT-32), the trading file those of the accounts screens (NEXT-33), the
    // runs file those of the run detail and its walk-forward folds (NEXT-39), the profiles file those of the profile list and its validator (NEXT-48), the alphas file those of Alpha Studio and New alpha (NEXT-47), the strategies file those of the strategy screens (NEXT-42) the bots file those of Enable and Disable and the refusals of the bot workspace (NEXT-46), the chat file those of Chat and the Bot Dock (NEXT-57), the research file those of the Research summary, the run page, Optimize and the period (UX-08e), the agents file those of the agent's page, its Skills tab, the slash menu and the dock's width (UX-08j), the plugins file those of the plugins list and the marketplace (UX-08m), the workers file those of Workers, Jobs and Run on (DIST-06), the alerts file those of a live session's alerts (FINAL-5707).
    const filled = ["workspace", "devices", "home", "settings", "schedules", "datasets", "trading", "runs", "profiles", "alphas", "strategies", "bots", "chat", "research", "agents", "plugins", "workers", "alerts"];
    for (const name of PAGE_AREAS.filter((area) => !filled.includes(area))) {
      expect(pageAreas[name as keyof typeof pageAreas], name).toEqual({});
    }
    for (const name of filled) {
      expect(Object.keys(pageAreas[name as keyof typeof pageAreas]).length, name).toBeGreaterThan(0);
    }
    expect(Object.keys(designAreas).sort()).toEqual([...DESIGN_AREAS].sort());
    expect(Object.keys(areas).length).toBe(Object.keys(designAreas).length + PAGE_AREAS.length);
    expect(Object.keys(catalog).length).toBeGreaterThan(2000);
    expect(catalog["Cancel"]).toBe("Hủy");
  });
});

describe("a catalog text", () => {
  it("shows in Vietnamese with vt-locale set to vi", () => {
    renderIn("vi", createElement(Button, { label: "Cancel", onPress: () => undefined }));
    expect(screen.getByRole("button", { name: "Hủy" })).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("vi");
  });

  it("stays English with vt-locale set to en, and follows a change of language without a new mount", () => {
    let set: (locale: Locale) => void = () => undefined;
    renderIn("en", createElement("div", null, createElement(Chooser, { onReady: (fn) => (set = fn) }), createElement(Button, { label: "Cancel", onPress: () => undefined })));
    const button = screen.getByRole("button", { name: "Cancel" });
    act(() => set("vi"));
    expect(screen.getByRole("button", { name: "Hủy" })).toBe(button);
    expect(localStorage.getItem(LOCALE_KEY)).toBe("vi");
    act(() => set("en"));
    expect(screen.getByRole("button", { name: "Cancel" })).toBe(button);
  });
});

describe("a text the catalog lacks, and a t(key) text", () => {
  it("stay as they are in Vietnamese", () => {
    renderIn("vi", createElement("div", null, jsx("p", { children: "A sentence no catalog has ever listed" }), createElement(Said)));
    expect(screen.getByText("A sentence no catalog has ever listed")).toBeInTheDocument();
    expect(screen.getByText(pageWords["alphas.sub"])).toBeInTheDocument();
  });

  it("are returned by the lookup itself unchanged, and English is never touched", () => {
    expect(translate("A sentence no catalog has ever listed", "vi")).toBe("A sentence no catalog has ever listed");
    expect(translate(pageWords["alphas.sub"], "vi")).toBe(pageWords["alphas.sub"]);
    expect(translate("Cancel", "en")).toBe("Cancel");
    expect(translate("Cancel", "vi")).toBe("Hủy");
  });
});
