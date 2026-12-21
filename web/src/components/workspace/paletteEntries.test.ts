import { describe, expect, it } from "vitest";
import { areaRoutes } from "../../routes";
import { accountEntries, actionEntries, screenEntries } from "./paletteEntries";
import { routeTableOf } from "./routeTable";

// The Command palette's entries (P1b): "New order on <account>" (SH-24), the design's order of the Go to rows (SH-25) and
// Generate examples asking over Home (SH-31).

const table = routeTableOf(areaRoutes);

describe("the palette's entries", () => {
  it("SH-24: has a new order on each account, which opens its order ticket", () => {
    const entries = accountEntries([{ key: "binance:main", environment: "LIVE", status: "live" }], table);
    expect(entries.map((entry) => entry.label)).toEqual(["Account binance:main", "New order on binance:main"]);
    expect(entries[1]).toMatchObject({ kind: "action", group: "account", detail: "Opens the order ticket", address: "/live/accounts?account=binance%3Amain&ticket=1", account: "binance:main" });
  });

  it("SH-25: lists Home first, then Live, before Research, Agents and Schedules", () => {
    const sections = screenEntries(table)
      .filter((entry) => entry.id.startsWith("screen:") && entry.detail !== null && !entry.detail.startsWith("System"))
      .map((entry) => entry.detail);
    const firsts = [...new Set(sections)];
    expect(firsts.slice(0, 2)).toEqual(["Home", "Live"]);
    expect(firsts.indexOf("Schedules")).toBeGreaterThan(firsts.indexOf("Agents"));
  });

  it("SH-31: Generate examples is Home with the question asked", () => {
    expect(actionEntries(table).find((entry) => entry.label === "Generate examples")?.address).toBe("/examples/generate");
  });
});
