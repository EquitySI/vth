import { SECTIONS, placeOf } from "../places";

describe("where an address lives", () => {
  it.each([
    ["/", "home", "overview"],
    ["/examples/generate", "home", "overview"],
    ["/paper", "live", "paper"],
    ["/connectors?account=binance:main&ticket=1", "live", "accounts"],
    ["/alerts?alert=al_1046", "live", "alerts"],
    ["/alphas/new", "research", "alphas"],
    ["/alphas/mom_demo", "research", "alphas"],
    ["/runs/compare?ids=r_1,r_2", "research", "runs"],
    ["/runs/book", "research", "runs"],
    ["/optimize/o_1", "research", "optimize"],
    ["/datasets/binance_spot_1m", "research", "data"],
    ["/profiles", "research", "profiles"],
    ["/strategies", "research", "strategies"],
    ["/strategies/crypto_core", "research", "strategies"],
    ["/bots", "bots", "bots"],
    ["/bots/demo-researcher", "bots", "bots"],
    ["/bots/schedules?schedule=father:morning-brief", "schedules", "schedules"],
    ["/trading", "live", "live"],
    ["/trading/orders", "live", "orders"],
    ["/trading/positions", "live", "positions"],
    ["/trading/logs", "live", "logs"],
    ["/chat?session=s_9a8b7c6d", "bots", "chat"],
    ["/settings", "system", "settings"],
    ["/devices", "system", "devices"],
    ["/pair", "system", "devices"],
    ["/connections", "system", "connections"],
    ["/tutorial", "system", "tutorial"],
  ] as const)("puts %s under %s, at %s", (address, section, view) => {
    expect(placeOf(address)).toEqual({ section, view });
  });

  it("marks nothing for an address of no screen", () => {
    expect(placeOf("/nowhere")).toEqual({ section: "home", view: null });
  });

  it.each(["/plugins", "/plugins?tab=js", "/plugins/js/yahoo-chart"])("puts %s under no view: it lands on Home", (address) => {
    expect(placeOf(address)).toEqual({ section: "home", view: null });
  });

  it("has no Plugins view in any section", () => {
    const views = Object.values(SECTIONS).flatMap((section) => section.views);
    expect(views.map((view) => view.id)).not.toContain("plugins");
    expect(views.map((view) => view.address)).not.toContain("/plugins");
    expect(views.map((view) => view.label)).not.toContain("Plugins");
  });

  it("has five sections beside the system menu, each opening its first view", () => {
    expect(Object.keys(SECTIONS)).toEqual(["home", "research", "live", "bots", "schedules", "system"]);
    for (const section of Object.values(SECTIONS)) {
      expect(section.views[0]?.address).toBe(section.address);
    }
  });
});
