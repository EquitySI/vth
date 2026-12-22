import type { QueryClient } from "@tanstack/react-query";
import type { PaletteItem, PaletteKind } from "../../design/contract/palette";
import type { LiveAccount } from "../../design/contract/overview";
import { SECTION_LABELS } from "../../screens/workspace/places";
import { hasScreen, type RouteTable } from "./routeTable";

// What the Command palette holds (Spec 16 section 18.31): the views of the sections, the pages of the system menu, the
// fixed actions, the accounts of the shell, and the alphas, runs, datasets and bots the pages cached. It sends no command
// and loads nothing: a list that is not cached yet is left out.

const make = (spec: Partial<PaletteItem> & Pick<PaletteItem, "id" | "kind" | "group" | "label">): PaletteItem => ({
  detail: null,
  address: null,
  action: null,
  keys: null,
  account: null,
  confirm: null,
  ...spec,
});

const record = (value: unknown): Record<string, unknown> => (typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {});
const list = (value: unknown): Record<string, unknown>[] => (Array.isArray(value) ? value.map(record) : []);
const text = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

/** The detail line of a view: its section, so the person knows where it is. */
const where = (section: keyof typeof SECTION_LABELS, said: string | null = null): string => (said ? `${SECTION_LABELS[section]}: ${said}` : SECTION_LABELS[section]);

const SYSTEM_PAGES: readonly { id: string; label: string; address: string; detail: string }[] = [
  { id: "settings", label: "Settings", address: "/settings", detail: "System: theme, language, update" },
  { id: "devices", label: "Devices", address: "/devices", detail: "System: paired phones" },
  { id: "workers", label: "Workers", address: "/workers", detail: "System: computers that run jobs for this main" },
  { id: "jobs", label: "Jobs", address: "/jobs", detail: "System: jobs placed on the main and its workers" },
  { id: "plugins", label: "Plugins", address: "/plugins", detail: "System: installed plugins" },
  { id: "tutorial", label: "Tutorial", address: "/tutorial", detail: "System: five steps from data to paper trading" },
];

/** The views and the pages: each route with a handle, then the system menu's pages whose screens exist. */
export function screenEntries(table: RouteTable): PaletteItem[] {
  // The design's order of the Go to rows: Home, Live, Research, Agents, Schedules.
  const order = ["home", "live", "research", "agents", "schedules"];
  const views = [...table.views].sort((a, b) => order.indexOf(a.section) - order.indexOf(b.section) || a.order - b.order);
  return [
    ...views.map((view) => make({ id: `screen:${view.view}`, kind: "screen", group: "go", label: view.label, detail: where(view.section), address: view.address })),
    ...SYSTEM_PAGES.filter((page) => hasScreen(table, page.address)).map((page) =>
      make({ id: `screen:${page.id}`, kind: "screen", group: page.id === "tutorial" ? "help" : "go", label: page.label, detail: page.detail, address: page.address }),
    ),
  ];
}

/** The fixed commands: the actions of Spec 16 section 18.31 that the app can do today. */
export function actionEntries(table: RouteTable): PaletteItem[] {
  const go = (id: string, label: string, detail: string, address: string): PaletteItem[] =>
    hasScreen(table, address) ? [make({ id: `go:${id}`, kind: "action", group: "run", label, detail, address })] : [];
  return [
    ...(hasScreen(table, "/research/alphas/new") ? [make({ id: "action:new_alpha", kind: "action", group: "run", label: "New alpha", detail: "Open Alpha Studio on a template", action: "new_alpha" })] : []),
    ...go("strategy", "New strategy", "Combine alphas, fit the weights and save a version", "/research/strategies/new"),
    ...go("generate", "Generate examples", "Alphas, data, runs and agents to start from", "/examples/generate"),
    ...go("book", "New book backtest", "Several legs on several profiles", "/research/runs/book"),
    ...go("download", "Download data", "A broker's market at 1m or 1d, the symbols of its list", "/research/datasets/download"),
    ...(hasScreen(table, "/devices") ? [make({ id: "action:pair_phone", kind: "action", group: "run", label: "Pair a phone", detail: "Make a code to pair a phone with this PC", action: "pair_phone" })] : []),
    make({ id: "action:toggle_theme", kind: "action", group: "run", label: "Change theme", detail: "Auto, light, dark", action: "toggle_theme" }),
    make({ id: "action:show_jobs", kind: "action", group: "run", label: "Show jobs", detail: "Running, queued and finished jobs", action: "show_jobs", keys: ["Ctrl", "J"] }),
    make({ id: "action:toggle_sidebar", kind: "action", group: "run", label: "Show or hide the sidebar", action: "toggle_sidebar", keys: ["Ctrl", "B"] }),
    make({ id: "action:toggle_dock", kind: "action", group: "help", label: "Ask an agent", detail: "Show or hide the Agent Dock", action: "toggle_dock", keys: ["Ctrl", "Shift", "D"] }),
  ];
}

/** Two entries for each account of the shell: its page, and a new order on it (the page with its order ticket open). */
export function accountEntries(accounts: readonly LiveAccount[], table: RouteTable): PaletteItem[] {
  if (!hasScreen(table, "/live/accounts")) {
    return [];
  }
  return accounts.flatMap((account) => {
    const page = `/live/accounts?account=${encodeURIComponent(account.key)}`;
    return [
      make({
        id: `go:account:${account.key}`,
        kind: "screen",
        group: "account",
        label: `Account ${account.key}`,
        detail: account.environment === "LIVE" ? "Live, real money" : "Sandbox, test money",
        address: page,
        account: account.key,
      }),
      make({ id: `go:order:${account.key}`, kind: "action", group: "account", label: `New order on ${account.key}`, detail: "Opens the order ticket", address: `${page}&ticket=1`, account: account.key }),
    ];
  });
}

const object = (kind: PaletteKind, id: string, detail: string | null, address: string): PaletteItem => make({ id: `${kind}:${id}`, kind, group: "go", label: id, detail, address });

/** The lists the pages cached while the person worked: nothing is fetched here. */
export function cachedEntries(qc: QueryClient): PaletteItem[] {
  const alphas = list(qc.getQueryData(["library"])).flatMap((row) => {
    const name = text(row.name);
    if (name === null || row.error) {
      return [];
    }
    const sharpe = typeof row.best_sharpe === "number" ? `Sharpe ${row.best_sharpe.toFixed(2)}` : "No run yet";
    return [object("alpha", name, sharpe, `/research/alphas/${encodeURIComponent(name)}`)];
  });
  const seen = new Set<string>();
  const runs = qc.getQueriesData<unknown>({ queryKey: ["runs"] }).flatMap(([, data]) =>
    list(record(data).runs).flatMap((run) => {
      const id = text(run.id);
      if (id === null || seen.has(id)) {
        return [];
      }
      seen.add(id);
      const made = text(run.created_at) ?? text(run.created);
      return [object("run", id, [text(run.alpha), made?.slice(0, 10) ?? null].filter(Boolean).join(", ") || null, `/research/runs/${encodeURIComponent(id)}`)];
    }),
  );
  const datasets = list(qc.getQueryData(["datasets"])).flatMap((row) => {
    const id = text(row.id);
    return id === null ? [] : [object("dataset", id, text(row.venue) ?? text(row.source), `/research/datasets/${encodeURIComponent(id)}`)];
  });
  const bots = list(record(qc.getQueryData(["bots"])).items).flatMap((row) => {
    const id = text(row.id);
    return id === null ? [] : [object("bot", id, row.enabled === false ? `${text(row.name) ?? id}, off` : text(row.name), `/agents/${encodeURIComponent(id)}`)];
  });
  return [...alphas, ...runs.slice(0, 40), ...datasets, ...bots];
}

export function paletteEntries(table: RouteTable, accounts: readonly LiveAccount[], qc: QueryClient): PaletteItem[] {
  return [...screenEntries(table), ...actionEntries(table), ...accountEntries(accounts, table), ...cachedEntries(qc)];
}
