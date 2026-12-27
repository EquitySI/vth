import { appRouteOf } from "../links";

describe("appRouteOf: the link table of Spec 30 section 14.9", () => {
  it("opens the account of a key in Live", () => {
    expect(appRouteOf("/connectors?account=binance:main")).toEqual({
      pathname: "/(tabs)/live",
      params: { account: "binance:main" },
    });
    expect(appRouteOf("/connectors?account=fake:main")).toEqual({
      pathname: "/(tabs)/live",
      params: { account: "fake:main" },
    });
  });

  it("decodes an encoded key", () => {
    expect(appRouteOf("/connectors?account=okx-sandbox%3Ademo")).toEqual({
      pathname: "/(tabs)/live",
      params: { account: "okx-sandbox:demo" },
    });
  });

  it("opens Schedules for a schedule that could not run, and the Feed for the home link", () => {
    expect(appRouteOf("/bots/schedules")).toEqual({ pathname: "/(tabs)/agents/schedules" });
    expect(appRouteOf("/")).toEqual({ pathname: "/(tabs)" });
  });

  it("returns null for any other link, so the row says Open this on the PC", () => {
    for (const link of [
      "",
      "/files/EXAMPLES.md",
      "/alerts",
      "/runs",
      "/runs/",
      "/runs/r_1",
      "/runs/r_1/extra",
      "/runs/r_1?x=1",
      "/connectors",
      "/connectors?account=",
      "/connectors?account=a&b=c",
      "/connectors?other=a",
      "/paper",
      "/paper/",
      "/paper?x=1",
      "//",
      "https://example.com/paper",
      "paper",
      "/connectors?account=%E0%A4%A",
      "/connectors?account=a b",
      "/runs/r_1#top",
    ]) {
      expect({ link, route: appRouteOf(link) }).toEqual({ link, route: null });
    }
  });
});
