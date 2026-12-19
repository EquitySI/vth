import { agents } from "./design/agents";
import { alpha } from "./design/alpha";
import { alphaSetup } from "./design/alphaSetup";
import { bots } from "./design/bots";
import { catalogdetail } from "./design/catalogdetail";
import { chat } from "./design/chat";
import { codemethod } from "./design/codemethod";
import { common } from "./design/common";
import { communitylist } from "./design/communitylist";
import { connectors } from "./design/connectors";
import { data } from "./design/data";
import { dnse } from "./design/dnse";
import { essentials } from "./design/essentials";
import { home } from "./design/home";
import { install } from "./design/install";
import { jsplugins } from "./design/jsplugins";
import { marketplace } from "./design/marketplace";
import { optimize } from "./design/optimize";
import { plugintab } from "./design/plugintab";
import { pluginview } from "./design/pluginview";
import { pluginviewdata } from "./design/pluginviewdata";
import { research } from "./design/research";
import { runs } from "./design/runs";
import { runslot } from "./design/runslot";
import { schedules } from "./design/schedules";
import { shell } from "./design/shell";
import { strategies } from "./design/strategies";
import { strategiesf } from "./design/strategiesf";
import { system } from "./design/system";
import { trading } from "./design/trading";
import { tutorial } from "./design/tutorial";
import { agents as pageAgents } from "./agents";
import { alerts as pageAlerts } from "./alerts";
import { alphas as pageAlphas } from "./alphas";
import { books as pageBooks } from "./books";
import { bots as pageBots } from "./bots";
import { chat as pageChat } from "./chat";
import { datasets as pageDatasets } from "./datasets";
import { devices as pageDevices } from "./devices";
import { home as pageHome } from "./home";
import { markets as pageMarkets } from "./markets";
import { paper as pagePaper } from "./paper";
import { plugins as pagePlugins } from "./plugins";
import { profiles as pageProfiles } from "./profiles";
import { research as pageResearch } from "./research";
import { runs as pageRuns } from "./runs";
import { schedules as pageSchedules } from "./schedules";
import { settings as pageSettings } from "./settings";
import { strategies as pageStrategies } from "./strategies";
import { trading as pageTrading } from "./trading";
import { workers as pageWorkers } from "./workers";
import { workspace as pageWorkspace } from "./workspace";

/** The design's catalogs, one file per area, as the design wrote them (`vi/design/`). The areas the app took over
 * first come last, so where two areas word one text differently the words the app has shown so far stay. */
export const designAreas = {
  agents, alpha, alphaSetup, catalogdetail, chat, codemethod, communitylist, connectors, dnse, essentials, install, jsplugins, marketplace, optimize,
  plugintab, pluginview, pluginviewdata, runs, runslot, strategiesf, tutorial,
  common, shell, home, trading, research, data, strategies, bots, schedules, system,
} as const;

/** One file per area of the screens still to be taken over, so that packages of one wave never edit the same
 * file: each adds the words the design lacks to its own. They start empty. */
export const pageAreas = {
  agents: pageAgents,
  alerts: pageAlerts,
  alphas: pageAlphas,
  books: pageBooks,
  bots: pageBots,
  chat: pageChat,
  datasets: pageDatasets,
  devices: pageDevices,
  home: pageHome,
  markets: pageMarkets,
  paper: pagePaper,
  plugins: pagePlugins,
  profiles: pageProfiles,
  research: pageResearch,
  runs: pageRuns,
  schedules: pageSchedules,
  settings: pageSettings,
  strategies: pageStrategies,
  trading: pageTrading,
  workers: pageWorkers,
  workspace: pageWorkspace,
} as const;

export const areas: Readonly<Record<string, Readonly<Record<string, string>>>> = {
  ...designAreas,
  ...Object.fromEntries(Object.entries(pageAreas).map(([name, words]) => [`page-${name}`, words])),
};

export const vi: Readonly<Record<string, string>> = Object.assign({}, ...Object.values(areas));
