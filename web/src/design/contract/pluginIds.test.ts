import { describe, expect, it } from "vitest";
import { displayId, jsPluginId, OFFICIAL_OWNER, ownerOf, pythonPackageId, shownName, shownParts, slugOf, tierOf } from "./pluginIds";

describe("plugin ids", () => {
  it("builds a JS id with a slash and a Python id with a dot", () => {
    expect(jsPluginId("kimnt93", "dnse-data")).toBe("kimnt93/dnse-data");
    expect(pythonPackageId("kimnt93", "ppo")).toBe("kimnt93.ppo");
  });

  it("shows a Python id with a slash and leaves a JS id as it is", () => {
    expect(displayId("kimnt93.ppo")).toBe("kimnt93/ppo");
    expect(displayId("equitysi.vietnam-ssi")).toBe("equitysi/vietnam-ssi");
    expect(displayId("kimnt93/dnse-data")).toBe("kimnt93/dnse-data");
    expect(displayId("dnse")).toBe("dnse");
  });

  it("reads the owner and the slug of both spellings", () => {
    expect(ownerOf("kimnt93.ppo")).toBe("kimnt93");
    expect(ownerOf("kimnt93/dnse-data")).toBe("kimnt93");
    expect(slugOf("kimnt93.ppo")).toBe("ppo");
    expect(slugOf("kimnt93/dnse-data")).toBe("dnse-data");
    expect(ownerOf("dnse")).toBeNull();
    expect(slugOf("dnse")).toBe("dnse");
  });

  it("tells official, community and built in apart", () => {
    expect(OFFICIAL_OWNER).toBe("equitysi");
    expect(tierOf("equitysi/yahoo-chart")).toBe("official");
    expect(tierOf("equitysi.exec")).toBe("official");
    expect(tierOf("kimnt93/dnse-data")).toBe("community");
    expect(tierOf("binance")).toBe("built_in");
  });

  it("shows an official plugin by its name alone, and any other as owner and name", () => {
    expect(shownName("equitysi/drawdown-chart")).toBe("drawdown-chart");
    expect(shownName("equitysi.bybit")).toBe("bybit");
    expect(shownName("kimnt93/trading-stats")).toBe("kimnt93/trading-stats");
    expect(shownName("kimnt93.ppo")).toBe("kimnt93/ppo");
    expect(shownName("my-feed")).toBe("my-feed");
    expect(shownParts("equitysi/drawdown-chart")).toEqual({ owner: null, name: "drawdown-chart" });
    expect(shownParts("kimnt93.ppo")).toEqual({ owner: "kimnt93", name: "ppo" });
  });

  it("follows the tier it is given, not the id: community and a tier that is not known keep the full id", () => {
    expect(shownName("equitysi/drawdown-chart", "official")).toBe("drawdown-chart");
    expect(shownName("equitysi/drawdown-chart", "community")).toBe("equitysi/drawdown-chart");
    expect(shownName("equitysi/drawdown-chart", null)).toBe("equitysi/drawdown-chart");
    expect(shownName("equitysi.bybit", null)).toBe("equitysi/bybit");
  });
});
