import { describe, expect, it } from "vitest";
import { displayId, jsPluginId, OFFICIAL_OWNER, ownerOf, pythonPackageId, slugOf, tierOf } from "./pluginIds";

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
});
