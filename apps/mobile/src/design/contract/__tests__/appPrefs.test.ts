import { DEFAULT_PREFS, DEFAULT_TABS, orderedTabs, restoredPrefs, type PlaceId } from "../appPrefs";

describe("the preferences a device kept", () => {
  it.each([null, undefined, 3, "x", [], {}])("are the defaults for %j", (raw) => {
    expect(restoredPrefs(raw)).toEqual({ ...DEFAULT_PREFS, tabs: [...DEFAULT_TABS] });
  });

  it("keep what is known and default the rest", () => {
    const kept = restoredPrefs({
      accent: "teal",
      textSize: "huge",
      density: "compact",
      feedCards: [{ id: "live", shown: false }, null, { id: "gone" }, { id: "alerts" }, { id: "live" }],
      newChat: { agent: "father", model: 4 },
      agentView: "settings",
    });
    expect(kept).toMatchObject({ accent: "teal", textSize: "standard", density: "compact", theme: "auto", agentView: "settings", newChat: { agent: "father", harness: null, model: null } });
    expect(kept.feedCards.map((card) => `${card.id}:${card.shown}`)).toEqual(["live:false", "alerts:true", "waiting:true", "agents:true", "chats:true", "computers:true"]);
  });

  it("read back what they were written as", () => {
    const prefs = restoredPrefs({ tabs: ["feed", "usage"], accent: "pink", textSize: "large" });
    expect(restoredPrefs(JSON.parse(JSON.stringify(prefs)))).toEqual(prefs);
  });
});

/** A small stream of numbers that is the same in every run. */
function numbers(seed: number) {
  let state = seed;
  return (to: number) => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return (state >>> 8) % to;
  };
}

const CASES = Number(process.env["LOGIC_CASES"] ?? 500);
const SOUP: unknown[] = [...DEFAULT_TABS, ...DEFAULT_TABS, "plugins", "Feed", "", null, 7, {}, ["feed"], "home", undefined];

describe("the order of the places", () => {
  it("PLACE-R1 has every place once and the Feed first, whatever was kept", () => {
    const next = numbers(1162);
    for (let at = 0; at < CASES; at += 1) {
      const kept = Array.from({ length: next(14) }, () => SOUP[next(SOUP.length)]);
      const tabs = orderedTabs(kept);
      expect([...tabs].sort()).toEqual([...DEFAULT_TABS].sort());
      expect(tabs[0]).toBe("feed");
      // What the person put in order stays in that order.
      const known = [...new Set(kept.filter((id): id is PlaceId => DEFAULT_TABS.some((place) => place === id)))].filter((id) => id !== "feed");
      expect(tabs.slice(1, known.length + 1)).toEqual(known);
    }
    for (const kept of [null, undefined, "feed", 3, { 0: "live" }]) {
      expect(orderedTabs(kept)).toEqual(DEFAULT_TABS);
    }
  });

  it("has a place it does not name yet at the end", () => {
    expect(orderedTabs(["usage", "plugins", "live", "feed", "usage"])).toEqual(["feed", "usage", "live", "agents", "chats", "activity", "schedules", "settings"]);
  });
});
