import { isValidElement, type ComponentType } from "react";
import { matchRoutes, Navigate, type RouteObject } from "react-router-dom";
import { renamedAddress } from "../src/screens/workspace/renamed";
import { describe, expect, it, vi } from "vitest";
import { Layout } from "../src/components/Layout";
import { Alerts } from "../src/pages/Alerts";
import { Alphas } from "../src/pages/Alphas";
import { AlphaPageRoute } from "../src/screens/alpha-detail/AlphaPageRoute";
import { BookForm } from "../src/pages/BookForm";
import { Bots } from "../src/pages/Bots";
import { BotWorkspace } from "../src/pages/BotWorkspace";
import { Chat } from "../src/pages/Chat";
import { Connections } from "../src/pages/Connections";
import { Connectors } from "../src/pages/Connectors";
import { DatasetView } from "../src/pages/DatasetView";
import { SymbolList } from "../src/pages/SymbolList";
import { Datasets } from "../src/pages/Datasets";
import { Devices } from "../src/pages/Devices";
import { Download } from "../src/pages/Download";
import { NewAlpha } from "../src/pages/NewAlpha";
import { Optimize } from "../src/pages/Optimize";
import { Examples } from "../src/pages/Examples";
import { Overview } from "../src/pages/Overview";
import { Plugins } from "../src/pages/Plugins";
import { Profiles } from "../src/pages/Profiles";
import { ResearchSummary } from "../src/pages/ResearchSummary";
import { RunDetail } from "../src/pages/RunDetail";
import { Runs } from "../src/pages/Runs";
import { Schedules } from "../src/pages/Schedules";
import { ScheduleRuns } from "../src/pages/ScheduleRuns";
import { Settings } from "../src/pages/Settings";
import { Setup } from "../src/pages/Setup";
import { Strategies } from "../src/pages/Strategies";
import { StrategyBuilder } from "../src/pages/StrategyBuilder";
import { StrategyDetail } from "../src/pages/StrategyDetail";
import { StrategyMethod } from "../src/pages/StrategyMethod";
import { Trading } from "../src/pages/Trading";
import { TradingLogs } from "../src/pages/TradingLogs";
import { TradingOrders } from "../src/pages/TradingOrders";
import { TradingPositions } from "../src/pages/TradingPositions";
import { AddWorkerPage, JobPage, JobsPage, WorkerPage, WorkersPage } from "../src/pages/Workers";
import { Tutorial } from "../src/pages/Tutorial";
import { alertsRoutes } from "../src/routes/alerts";
import { alphasRoutes } from "../src/routes/alphas";
import { botsRoutes } from "../src/routes/bots";
import { chatRoutes } from "../src/routes/chat";
import { datasetsRoutes } from "../src/routes/datasets";
import { homeRoutes } from "../src/routes/home";
import { appRoutes, areaRoutes } from "../src/routes";
import { Renamed, redirectRoutes } from "../src/routes/redirects";
import { researchRoutes } from "../src/routes/research";
import { profilesRoutes } from "../src/routes/profiles";
import { RunsCompare, runsRoutes } from "../src/routes/runs";
import { schedulesRoutes } from "../src/routes/schedules";
import { strategiesRoutes } from "../src/routes/strategies";
import { systemRoutes } from "../src/routes/system";
import { tradingRoutes } from "../src/routes/trading";
import { WelcomePage } from "../src/screens/generate-examples/WelcomePage";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

// The URL tree (UX-08c): every address and the page it shows. The screens keep their files; their addresses moved.
const TREE: [string, string, ComponentType][] = [
  ["/", "/", Overview],
  ["/examples", "/examples", Examples],
  ["/examples/generate", "/examples/generate", Overview],
  ["/research/summary", "/research/summary", ResearchSummary],
  ["/research/alphas", "/research/alphas", Alphas],
  ["/research/alphas/new", "/research/alphas/new", NewAlpha],
  ["/research/alphas/ema_cross", "/research/alphas/:name", AlphaPageRoute],
  ["/research/runs", "/research/runs", Runs],
  ["/research/runs/book", "/research/runs/book", BookForm],
  ["/research/runs/compare", "/research/runs/compare", RunsCompare],
  ["/research/runs/r_1", "/research/runs/:id", RunDetail],
  ["/research/optimize", "/research/optimize", Optimize],
  ["/research/optimize/job_1", "/research/optimize/:id", Optimize],
  ["/research/strategies", "/research/strategies", Strategies],
  ["/research/strategies/new", "/research/strategies/new", StrategyBuilder],
  ["/research/strategies/method", "/research/strategies/method", StrategyMethod],
  ["/research/strategies/crypto_core", "/research/strategies/:name", StrategyDetail],
  ["/research/datasets", "/research/datasets", Datasets],
  ["/research/datasets/download", "/research/datasets/download", Download],
  ["/research/datasets/lists/binance_spot", "/research/datasets/lists/:market", SymbolList],
  ["/research/datasets/btc_1d", "/research/datasets/:id", DatasetView],
  ["/research/profiles", "/research/profiles", Profiles],
  ["/live", "/live", Trading],
  ["/live/accounts", "/live/accounts", Connectors],
  ["/live/connectors", "/live/connectors", Connections],
  ["/trading/orders", "/trading/orders", TradingOrders],
  ["/trading/positions", "/trading/positions", TradingPositions],
  ["/trading/logs", "/trading/logs", TradingLogs],
  ["/alerts", "/alerts", Alerts],
  ["/schedules", "/schedules", Schedules],
  ["/schedules/runs", "/schedules/runs", ScheduleRuns],
  ["/agents", "/agents", Bots],
  ["/agents/ada", "/agents/:id", BotWorkspace],
  ["/chat", "/chat", Chat],
  ["/plugins", "/plugins", Plugins],
  ["/tutorial", "/tutorial", Tutorial],
  ["/welcome", "/welcome", WelcomePage],
  ["/setup", "/setup", Setup],
  ["/devices", "/devices", Devices],
  // The pair page of a phone's link opens Devices (Spec 30 section 12.6).
  ["/pair", "/pair", Navigate as ComponentType],
  ["/workers", "/workers", WorkersPage],
  ["/workers/add", "/workers/add", AddWorkerPage],
  ["/workers/n_1", "/workers/:id", WorkerPage],
  ["/jobs", "/jobs", JobsPage],
  ["/jobs/job_1", "/jobs/:id", JobPage],
];

// Every old address, and where it is served now (the design's redirect table, address.ts:51-130).
const OLD: [string, string][] = [
  ["/trading", "/live"],
  ["/trading?x=1#top", "/live?x=1#top"],
  ["/bots", "/agents"],
  ["/bots/ada?tab=skills", "/agents/ada?tab=skills"],
  // Schedules has its own place in the left bar (UX11-16): the old addresses under Agents and Bots go there.
  ["/bots/schedules", "/schedules"],
  ["/bots/schedules/runs?state=failed", "/schedules/runs?state=failed"],
  ["/agents/schedules", "/schedules"],
  ["/agents/schedules?schedule=father%3Amorning-brief", "/schedules?schedule=father%3Amorning-brief"],
  ["/agents/schedules?schedule=father/morning-brief", "/schedules?schedule=father/morning-brief"],
  ["/agents/schedules/runs", "/schedules/runs"],
  ["/agents/schedules/runs?range=7d&bot=father#top", "/schedules/runs?range=7d&bot=father#top"],
  ["/research", "/research/summary"],
  ["/alphas", "/research/alphas"],
  ["/alphas/new", "/research/alphas/new"],
  // The old studio: ?alpha= opens the alpha's page, and ?panel= is the tab of the panel's content now.
  ["/alphas?alpha=ema_cross", "/research/alphas/ema_cross"],
  ["/alphas?alpha=ema%20cross&run=r_1#top", "/research/alphas/ema%20cross?run=r_1#top"],
  ["/alphas?q=ema", "/research/alphas?q=ema"],
  ["/alphas/ema_cross?panel=code", "/research/alphas/ema_cross?tab=code"],
  ["/alphas/ema_cross?panel=lint", "/research/alphas/ema_cross?tab=code"],
  ["/alphas/ema_cross?panel=results&run=r_1", "/research/alphas/ema_cross?run=r_1&tab=results"],
  ["/alphas/ema_cross?panel=request", "/research/alphas/ema_cross?tab=optimize"],
  ["/alphas/ema_cross?panel=params", "/research/alphas/ema_cross?tab=setup"],
  ["/alphas/ema_cross?panel=code&tab=results", "/research/alphas/ema_cross?tab=results"],
  ["/alphas/ema_cross?panel=", "/research/alphas/ema_cross"],
  ["/alphas/ema_cross", "/research/alphas/ema_cross"],
  ["/runs", "/research/runs"],
  ["/runs?alpha=mom_demo&page=2", "/research/runs?alpha=mom_demo&page=2"],
  ["/runs/book", "/research/runs/book"],
  ["/runs/r_1", "/research/runs/r_1"],
  ["/optimize", "/research/optimize"],
  ["/optimize/job_1", "/research/optimize/job_1"],
  ["/strategies", "/research/strategies"],
  ["/strategies/new?step=results", "/research/strategies/new?step=results"],
  ["/strategies/crypto_core", "/research/strategies/crypto_core"],
  ["/datasets", "/research/datasets"],
  ["/datasets/download", "/research/datasets/download"],
  ["/datasets/lists/binance_spot", "/research/datasets/lists/binance_spot"],
  ["/datasets/btc_1d?view=sql", "/research/datasets/btc_1d?view=sql"],
  ["/ohlcv", "/research/datasets?state=downloaded"],
  ["/profiles", "/research/profiles"],
  ["/connectors", "/live/accounts"],
  ["/connectors?account=binance:main", "/live/accounts?account=binance:main"],
  ["/connections", "/live/connectors?view=export"],
  ["/connections?tab=acting", "/live/connectors?view=export&tab=acting"],
  ["/paper", "/research/runs?kind=paper"],
  ["/paper?session=s1", "/research/runs?kind=paper"],
  // The Data section of the old Settings is the Storage panel of Datasets, in one step.
  ["/settings?section=data", "/research/datasets?panel=storage"],
  ["/settings?section=data#top", "/research/datasets?panel=storage#top"],
  ["/settings?section=general", "/settings?tab=general"],
  ["/research/boards/movers", "/plugins"],
  ["/live/boards/movers", "/plugins"],
];

const type = (route: RouteObject | undefined) => (isValidElement(route?.element) ? route.element.type : undefined);

describe("the routes", () => {
  it.each(TREE)("%s shows its page", (address, pattern, Page) => {
    const matches = matchRoutes(appRoutes, address);
    const leaf = matches?.at(-1)?.route;
    expect(leaf?.path).toBe(pattern);
    expect(type(leaf)).toBe(Page);
    expect(type(matches?.[0]?.route)).toBe(Layout);
  });

  it("serve Settings through the page that sends the old ?section= on", () => {
    const leaf = matchRoutes(appRoutes, "/settings")?.at(-1)?.route;
    expect(type(leaf)).toBe(Renamed);
    expect(isValidElement(leaf?.element) && isValidElement((leaf.element.props as { page?: unknown }).page) ? (leaf.element.props as { page: { type: unknown } }).page.type : null).toBe(Settings);
  });

  it.each(OLD)("send the old address %s to %s", (old, now) => {
    const leaf = matchRoutes(appRoutes, old.split(/[?#]/)[0] ?? old)?.at(-1)?.route;
    expect(type(leaf)).toBe(Renamed);
    expect(renamedAddress(old)).toBe(now);
  });

  it("send a new address nowhere: none of them is an old one", () => {
    for (const [address] of TREE) {
      expect(renamedAddress(address), address).toBeNull();
    }
    expect(renamedAddress("/settings?tab=data")).toBeNull();
    expect(renamedAddress("/plugins?tab=python")).toBeNull();
  });

  it("keep every address once and no other", () => {
    const paths = areaRoutes.map((route) => route.path).sort();
    const old = redirectRoutes.map((route) => route.path);
    expect(paths).toEqual([...TREE.map(([, pattern]) => pattern), "/settings", ...old].sort());
    expect(new Set(paths).size).toBe(paths.length);
  });

  it("put every address under one layout, once", () => {
    expect(appRoutes).toHaveLength(1);
    expect(appRoutes[0]?.children).toBe(areaRoutes);
  });

  it("split by area: each file has its own addresses, none twice", () => {
    const byArea: Record<string, RouteObject[]> = {
      home: homeRoutes,
      research: researchRoutes,
      alphas: alphasRoutes,
      runs: runsRoutes,
      datasets: datasetsRoutes,
      profiles: profilesRoutes,
      strategies: strategiesRoutes,
      trading: tradingRoutes,
      alerts: alertsRoutes,
      bots: botsRoutes,
      schedules: schedulesRoutes,
      chat: chatRoutes,
      system: systemRoutes,
      redirects: redirectRoutes,
    };
    const all = Object.values(byArea).flatMap((routes) => routes.map((route) => route.path));
    expect(new Set(all).size).toBe(all.length);
    expect(byArea.strategies?.map((route) => route.path)).toEqual(["/research/strategies", "/research/strategies/new", "/research/strategies/method", "/research/strategies/:name"]);
    expect(byArea.alerts?.map((route) => route.path)).toEqual(["/alerts"]);
    expect(byArea.trading?.map((route) => route.path)).toEqual(["/live", "/live/accounts", "/live/connectors", "/trading/orders", "/trading/positions", "/trading/logs"]);
    expect(byArea.runs?.map((route) => route.path).sort()).toEqual(["/research/optimize", "/research/optimize/:id", "/research/runs", "/research/runs/:id", "/research/runs/book", "/research/runs/compare"]);
  });

  it("send an address nobody serves to no page", () => {
    expect(matchRoutes(appRoutes, "/nowhere")?.at(-1)?.route.path).toBeUndefined();
  });
});
