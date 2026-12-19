import type { IconName } from "../../design/primitives";
import { pluginOf } from "./places";

// What an address is called: an icon and a title, the object's name or id (Spec 16 section 13.3).
// The palette's recent places and the app's "Open this on the PC" use it without loading any screen.

interface Meta {
  title: string;
  icon: IconName;
}

const FIXED: Record<string, Meta> = {
  "/": { title: "Home", icon: "home" },
  "/live": { title: "Live", icon: "zap" },
  "/research/summary": { title: "Research", icon: "flask" },
  "/trading/orders": { title: "Orders", icon: "runs" },
  "/trading/positions": { title: "Positions", icon: "layers" },
  "/trading/logs": { title: "Logs", icon: "terminal" },
  "/research/alphas": { title: "Alphas", icon: "flask" },
  "/research/alphas/new": { title: "New alpha", icon: "flask" },
  "/research/strategies": { title: "Strategies", icon: "merge" },
  "/research/strategies/new": { title: "New strategy", icon: "merge" },
  "/research/runs": { title: "Runs", icon: "runs" },
  "/research/runs/book": { title: "New book backtest", icon: "layers" },
  "/research/runs/compare": { title: "Compare runs", icon: "chart" },
  "/research/optimize": { title: "Optimize", icon: "optimize" },
  "/research/datasets": { title: "Datasets", icon: "database" },
  "/research/datasets/download": { title: "Download data", icon: "download" },
  "/research/profiles": { title: "Profiles", icon: "sliders" },
  "/live/accounts": { title: "Accounts", icon: "plug" },
  "/live/connectors": { title: "Connectors", icon: "key" },
  "/agents": { title: "Agents", icon: "bot" },
  "/schedules": { title: "Schedules", icon: "calendar" },
  "/schedules/runs": { title: "Schedule runs", icon: "calendar" },
  "/chat": { title: "Chat", icon: "message" },
  "/plugins": { title: "Plugins", icon: "puzzle" },
  "/devices": { title: "Devices", icon: "phone" },
  "/jobs": { title: "Jobs", icon: "layers" },
  "/workers": { title: "Workers", icon: "server" },
  "/workers/add": { title: "Add worker", icon: "server" },
  "/settings": { title: "Settings", icon: "settings" },
  "/alerts": { title: "Alerts", icon: "bell" },
  "/setup": { title: "Setup", icon: "settings" },
  "/tutorial": { title: "Tutorial", icon: "book" },
};

/** The name in the old address of a JS plugin, `/plugins/js/<name>`. */
function legacyPlugin(path: string): string | null {
  const name = /^\/plugins\/js\/([^/]+)$/.exec(path)?.[1];
  return name ? decodeURIComponent(name) : null;
}

export function describeAddress(address: string): Meta {
  const at = address.indexOf("?");
  const path = at === -1 ? address : address.slice(0, at);
  const query = new URLSearchParams(at === -1 ? "" : address.slice(at));
  const fixed = FIXED[path];
  if (fixed) {
    const account = path === "/live/accounts" ? query.get("account") : null;
    if (account && query.get("ticket") === "1") {
      return { title: `Order ${account}`, icon: "plug" };
    }
    const alert = path === "/alerts" ? query.get("alert") : null;
    if (alert) {
      return { title: `Alert ${alert}`, icon: "bell" };
    }
    return account ? { title: account, icon: "plug" } : fixed;
  }
  const plugin = pluginOf(path) ?? legacyPlugin(path);
  if (plugin) {
    return { title: plugin, icon: "puzzle" };
  }
  const dataset = /^\/research\/datasets\/([^/]+)$/.exec(path);
  if (dataset && dataset[1] !== "download") {
    return { title: dataset[1] ?? path, icon: "database" };
  }
  const run = /^\/research\/runs\/([^/]+)$/.exec(path);
  if (run) {
    return { title: run[1] ?? path, icon: "chart" };
  }
  const optimization = /^\/research\/optimize\/([^/]+)$/.exec(path);
  if (optimization) {
    return { title: optimization[1] ?? path, icon: "optimize" };
  }
  const strategy = /^\/research\/strategies\/([^/]+)$/.exec(path);
  if (strategy) {
    return { title: strategy[1] ?? path, icon: "merge" };
  }
  const alpha = /^\/research\/alphas\/([^/]+)$/.exec(path);
  if (alpha) {
    return { title: alpha[1] ?? path, icon: "flask" };
  }
  return { title: path, icon: "file" };
}
