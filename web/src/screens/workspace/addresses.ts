import type { IconName } from "../../design/primitives";

// What an address is called: an icon and a title, the object's name or id (Spec 16 section 13.3).
// The palette's recent places and the app's "Open this on the PC" use it without loading any screen.

interface Meta {
  title: string;
  icon: IconName;
}

const FIXED: Record<string, Meta> = {
  "/": { title: "Home", icon: "home" },
  "/trading": { title: "Live trading", icon: "zap" },
  "/trading/orders": { title: "Orders", icon: "runs" },
  "/trading/positions": { title: "Positions", icon: "layers" },
  "/trading/logs": { title: "Logs", icon: "terminal" },
  "/alphas": { title: "Alphas", icon: "flask" },
  "/alphas/new": { title: "New alpha", icon: "flask" },
  "/strategies": { title: "Strategies", icon: "merge" },
  "/strategies/new": { title: "New strategy", icon: "merge" },
  "/runs": { title: "Runs", icon: "runs" },
  "/runs/book": { title: "New book backtest", icon: "layers" },
  "/runs/compare": { title: "Compare runs", icon: "chart" },
  "/optimize": { title: "Optimize", icon: "optimize" },
  "/datasets": { title: "Data", icon: "database" },
  "/datasets/download": { title: "Download data", icon: "download" },
  "/profiles": { title: "Profiles", icon: "sliders" },
  "/paper": { title: "Paper", icon: "paper" },
  "/connectors": { title: "Accounts", icon: "plug" },
  "/bots": { title: "Bots", icon: "bot" },
  "/bots/schedules": { title: "Schedules", icon: "calendar" },
  "/chat": { title: "Chat", icon: "message" },
  "/plugins": { title: "Plugins", icon: "puzzle" },
  "/connections": { title: "Connections", icon: "key" },
  "/devices": { title: "Devices", icon: "phone" },
  "/settings": { title: "Settings", icon: "settings" },
  "/alerts": { title: "Alerts", icon: "bell" },
  "/setup": { title: "Setup", icon: "settings" },
  "/tutorial": { title: "Tutorial", icon: "book" },
};

export function describeAddress(address: string): Meta {
  const at = address.indexOf("?");
  const path = at === -1 ? address : address.slice(0, at);
  const query = new URLSearchParams(at === -1 ? "" : address.slice(at));
  const fixed = FIXED[path];
  if (fixed) {
    const account = path === "/connectors" ? query.get("account") : null;
    if (account && query.get("ticket") === "1") {
      return { title: `Order ${account}`, icon: "plug" };
    }
    const alert = path === "/alerts" ? query.get("alert") : null;
    if (alert) {
      return { title: `Alert ${alert}`, icon: "bell" };
    }
    return account ? { title: account, icon: "plug" } : fixed;
  }
  const jsPlugin = /^\/plugins\/js\/([^/]+)$/.exec(path);
  if (jsPlugin) {
    return { title: decodeURIComponent(jsPlugin[1] ?? path), icon: "puzzle" };
  }
  const dataset = /^\/datasets\/([^/]+)$/.exec(path);
  if (dataset && dataset[1] !== "download") {
    return { title: dataset[1] ?? path, icon: "database" };
  }
  const run = /^\/runs\/([^/]+)$/.exec(path);
  if (run) {
    return { title: run[1] ?? path, icon: "chart" };
  }
  const optimization = /^\/optimize\/([^/]+)$/.exec(path);
  if (optimization) {
    return { title: optimization[1] ?? path, icon: "optimize" };
  }
  const strategy = /^\/strategies\/([^/]+)$/.exec(path);
  if (strategy) {
    return { title: strategy[1] ?? path, icon: "merge" };
  }
  const alpha = /^\/alphas\/([^/]+)$/.exec(path);
  if (alpha) {
    return { title: alpha[1] ?? path, icon: "flask" };
  }
  return { title: path, icon: "file" };
}
