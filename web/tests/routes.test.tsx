import { isValidElement, type ComponentType } from "react";
import { matchRoutes, Navigate, type RouteObject } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { Layout } from "../src/components/Layout";
import { Alerts } from "../src/pages/Alerts";
import { Alphas } from "../src/pages/Alphas";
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
import { Paper } from "../src/pages/Paper";
import { Plugins } from "../src/pages/Plugins";
import { Profiles } from "../src/pages/Profiles";
import { RunDetail } from "../src/pages/RunDetail";
import { Runs } from "../src/pages/Runs";
import { Schedules } from "../src/pages/Schedules";
import { ScheduleRuns } from "../src/pages/ScheduleRuns";
import { Settings } from "../src/pages/Settings";
import { Setup } from "../src/pages/Setup";
import { Strategies } from "../src/pages/Strategies";
import { StrategyBuilder } from "../src/pages/StrategyBuilder";
import { StrategyDetail } from "../src/pages/StrategyDetail";
import { Studio } from "../src/pages/Studio";
import { Trading } from "../src/pages/Trading";
import { TradingLogs } from "../src/pages/TradingLogs";
import { TradingOrders } from "../src/pages/TradingOrders";
import { TradingPositions } from "../src/pages/TradingPositions";
import { Tutorial } from "../src/pages/Tutorial";
import { alertsRoutes } from "../src/routes/alerts";
import { alphasRoutes } from "../src/routes/alphas";
import { botsRoutes } from "../src/routes/bots";
import { chatRoutes } from "../src/routes/chat";
import { datasetsRoutes } from "../src/routes/datasets";
import { homeRoutes } from "../src/routes/home";
import { appRoutes, areaRoutes } from "../src/routes";
import { paperRoutes } from "../src/routes/paper";
import { profilesRoutes } from "../src/routes/profiles";
import { runsRoutes } from "../src/routes/runs";
import { schedulesRoutes } from "../src/routes/schedules";
import { strategiesRoutes } from "../src/routes/strategies";
import { systemRoutes } from "../src/routes/system";
import { tradingRoutes } from "../src/routes/trading";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

// The route table as `web/src/main.tsx` had it before the split: every address and the page it shows (and /examples, which Home opens).
const TODAY: [string, string, ComponentType][] = [
  ["/", "/", Overview],
  ["/examples", "/examples", Examples],
  ["/alphas", "/alphas", Alphas],
  ["/alphas/new", "/alphas/new", NewAlpha],
  ["/alphas/ema_cross", "/alphas/:name", Studio],
  ["/optimize", "/optimize", Optimize],
  ["/optimize/job_1", "/optimize/:id", Optimize],
  ["/strategies", "/strategies", Strategies],
  ["/strategies/new", "/strategies/new", StrategyBuilder],
  ["/strategies/crypto_core", "/strategies/:name", StrategyDetail],
  ["/paper", "/paper", Paper],
  ["/alerts", "/alerts", Alerts],
  ["/connectors", "/connectors", Connectors],
  ["/trading", "/trading", Trading],
  ["/trading/orders", "/trading/orders", TradingOrders],
  ["/trading/positions", "/trading/positions", TradingPositions],
  ["/trading/logs", "/trading/logs", TradingLogs],
  ["/plugins", "/plugins", Plugins],
  ["/connections", "/connections", Connections],
  ["/runs", "/runs", Runs],
  ["/runs/book", "/runs/book", BookForm],
  ["/runs/r_1", "/runs/:id", RunDetail],
  // The OHLCV store is gone (D-122): its address redirects to the datasets that are downloaded.
  ["/ohlcv", "/ohlcv", Navigate as ComponentType],
  ["/datasets", "/datasets", Datasets],
  ["/datasets/download", "/datasets/download", Download],
  ["/datasets/lists/binance_spot", "/datasets/lists/:market", SymbolList],
  ["/datasets/btc_1d", "/datasets/:id", DatasetView],
  ["/profiles", "/profiles", Profiles],
  ["/bots", "/bots", Bots],
  ["/bots/schedules", "/bots/schedules", Schedules],
  ["/bots/schedules/runs", "/bots/schedules/runs", ScheduleRuns],
  ["/bots/ada", "/bots/:id", BotWorkspace],
  ["/chat", "/chat", Chat],
  ["/tutorial", "/tutorial", Tutorial],
  ["/setup", "/setup", Setup],
  ["/settings", "/settings", Settings],
  ["/devices", "/devices", Devices],
  // The pair page of a phone's link opens Devices (Spec 30 section 12.6).
  ["/pair", "/pair", Navigate as ComponentType],
];

const type = (route: RouteObject | undefined) => (isValidElement(route?.element) ? route.element.type : undefined);

describe("the routes", () => {
  it.each(TODAY)("%s still shows the same page", (address, pattern, Page) => {
    const matches = matchRoutes(appRoutes, address);
    const leaf = matches?.at(-1)?.route;
    expect(leaf?.path).toBe(pattern);
    expect(type(leaf)).toBe(Page);
    expect(type(matches?.[0]?.route)).toBe(Layout);
  });

  it("keep every address and add only the four of live trading", () => {
    const paths = areaRoutes.map((route) => route.path).sort();
    expect(paths).toEqual(TODAY.map(([, pattern]) => pattern).sort());
    expect(areaRoutes).toHaveLength(TODAY.length);
  });

  it("put every address under one layout, once", () => {
    expect(appRoutes).toHaveLength(1);
    expect(appRoutes[0]?.children).toBe(areaRoutes);
  });

  it("split by area: each file has its own addresses, none twice, and the later areas start empty", () => {
    const byArea: Record<string, RouteObject[]> = {
      home: homeRoutes,
      alphas: alphasRoutes,
      runs: runsRoutes,
      datasets: datasetsRoutes,
      profiles: profilesRoutes,
      strategies: strategiesRoutes,
      paper: paperRoutes,
      trading: tradingRoutes,
      alerts: alertsRoutes,
      bots: botsRoutes,
      schedules: schedulesRoutes,
      chat: chatRoutes,
      system: systemRoutes,
    };
    expect(Object.keys(byArea)).toHaveLength(13);
    const all = Object.values(byArea).flatMap((routes) => routes.map((route) => route.path));
    expect(new Set(all).size).toBe(all.length);
    expect(byArea.strategies?.map((route) => route.path)).toEqual(["/strategies", "/strategies/new", "/strategies/:name"]);
    expect(byArea.alerts?.map((route) => route.path)).toEqual(["/alerts"]);
    expect(byArea.trading?.map((route) => route.path)).toEqual(["/trading", "/connectors", "/trading/orders", "/trading/positions", "/trading/logs"]);
    expect(byArea.runs?.map((route) => route.path).sort()).toEqual(["/optimize", "/optimize/:id", "/runs", "/runs/:id", "/runs/book"]);
  });

  it("send an address nobody serves to no page", () => {
    expect(matchRoutes(appRoutes, "/nowhere")?.at(-1)?.route.path).toBeUndefined();
  });
});
