import { bots } from "./design/bots";
import { common } from "./design/common";
import { data } from "./design/data";
import { home } from "./design/home";
import { research } from "./design/research";
import { schedules } from "./design/schedules";
import { shell } from "./design/shell";
import { strategies } from "./design/strategies";
import { system } from "./design/system";
import { trading } from "./design/trading";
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
import { profiles as pageProfiles } from "./profiles";
import { runs as pageRuns } from "./runs";
import { schedules as pageSchedules } from "./schedules";
import { settings as pageSettings } from "./settings";
import { strategies as pageStrategies } from "./strategies";
import { trading as pageTrading } from "./trading";
import { workspace as pageWorkspace } from "./workspace";

/** The design's catalogs, one file per area, as the design wrote them (`vi/design/`). */
export const designAreas = { common, shell, home, trading, research, data, strategies, bots, schedules, system } as const;

/** One file per area of the screens still to be taken over, so that packages of one wave never edit the same
 * file: each adds the words the design lacks to its own. They start empty. */
export const pageAreas = {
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
  profiles: pageProfiles,
  runs: pageRuns,
  schedules: pageSchedules,
  settings: pageSettings,
  strategies: pageStrategies,
  trading: pageTrading,
  workspace: pageWorkspace,
} as const;

export const areas: Readonly<Record<string, Readonly<Record<string, string>>>> = {
  ...designAreas,
  ...Object.fromEntries(Object.entries(pageAreas).map(([name, words]) => [`page-${name}`, words])),
};

export const vi: Readonly<Record<string, string>> = Object.assign({}, ...Object.values(areas));
