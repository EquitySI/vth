import type { DataSort, FilterOp } from "../../design/contract/datasets";

// What the explorer shows, as an address (Spec 16 section 13.2). Each view writes its own keys:
//   /datasets/:id?symbols=BTCUSDT&from=2024-03-01&to=2024-03-31&columns=datetime,close
//                &filter=close:gt:40000&sort=volume&dir=desc&page=2        the Table view
//   /datasets/:id?view=chart&symbols=BTCUSDT,ETHUSDT&symbol=ETHUSDT&from=2024-03-01&to=2024-03-31  the Chart view
//   (the symbols and the period are the toolbar's, the same in every view; `symbol` is the one of the picked drawn now)
//   /datasets/:id?view=sql&sql=SELECT ...&page=2                           the SQL view (PC)
// and facts=hidden when the side panel is closed. A reload and the Back button bring the same view back.

export type View = "table" | "chart" | "sql";

/** A filter as the address and the builder hold it: `in`, `not_in` and `between` write their values with
 * commas; `is_null` and `not_null` have none. */
export interface Filter {
  column: string;
  op: FilterOp;
  value: string;
}

export interface ExploreAddress {
  view: View;
  /** The columns shown; [] is every column. */
  columns: string[];
  /** The symbols of the table; [] is every symbol. */
  symbols: string[];
  /** The period of the table and of the chart, as days; null: from the first bar, to the last. */
  from: string | null;
  to: string | null;
  filters: Filter[];
  sort: DataSort | null;
  /** The page of the table (50 rows) or of the query's result (100 rows). */
  page: number;
  /** The query that was run; "" when none was. */
  sql: string;
  /** The symbol of the chart; null: the first. */
  symbol: string | null;
  factsHidden: boolean;
}

export const OPS: readonly FilterOp[] = [
  "eq",
  "ne",
  "gt",
  "ge",
  "lt",
  "le",
  "in",
  "not_in",
  "between",
  "contains",
  "starts_with",
  "is_null",
  "not_null",
];

export const takesNoValue = (op: FilterOp): boolean => op === "is_null" || op === "not_null";

/** "close:gt:40000". A value may hold colons of its own. */
function parseFilter(text: string): Filter | null {
  const first = text.indexOf(":");
  const second = text.indexOf(":", first + 1);
  if (first <= 0 || second === -1) {
    return null;
  }
  const op = OPS.find((item) => item === text.slice(first + 1, second));
  const value = text.slice(second + 1);
  return op && (value || takesNoValue(op)) ? { column: text.slice(0, first), op, value } : null;
}

const day = (text: string | null) => (text && /^\d{4}-\d\d-\d\d$/.test(text) ? text : null);
const list = (text: string | null) => (text ?? "").split(",").filter(Boolean);

export const FIRST_VIEW: ExploreAddress = {
  view: "table",
  columns: [],
  symbols: [],
  from: null,
  to: null,
  filters: [],
  sort: null,
  page: 1,
  sql: "",
  symbol: null,
  factsHidden: false,
};

/** The symbol the chart draws: the one asked for when it is among the picked, else the first picked, else the dataset's first. */
export function chartSymbol(view: Pick<ExploreAddress, "symbol" | "symbols">, all: readonly string[]): string {
  if (view.symbol && (view.symbols.length === 0 || view.symbols.includes(view.symbol))) {
    return view.symbol;
  }
  return view.symbols[0] ?? all[0] ?? "";
}

export function parseExploreAddress(query: URLSearchParams): ExploreAddress {
  const asked = query.get("view");
  const column = query.get("sort");
  const page = Number(query.get("page"));
  return {
    view: asked === "chart" || asked === "sql" ? asked : "table",
    columns: list(query.get("columns")),
    // An older chart address named its one symbol alone.
    symbols: list(query.get("symbols")).length > 0 ? list(query.get("symbols")) : asked === "chart" ? list(query.get("symbol")) : [],
    from: day(query.get("from")),
    to: day(query.get("to")),
    filters: query.getAll("filter").flatMap((text) => parseFilter(text) ?? []),
    sort: column ? { column, desc: query.get("dir") === "desc" } : null,
    page: Number.isInteger(page) && page > 1 ? page : 1,
    sql: query.get("sql") ?? "",
    symbol: query.get("symbol"),
    factsHidden: query.get("facts") === "hidden",
  };
}

export function exploreAddress(id: string, view: ExploreAddress): string {
  const query = new URLSearchParams();
  const set = (key: string, value: string | null) => {
    if (value) {
      query.set(key, value);
    }
  };
  if (view.view !== "table") {
    query.set("view", view.view);
  }
  if (view.view === "table") {
    set("symbols", view.symbols.join(","));
    set("from", view.from);
    set("to", view.to);
    set("columns", view.columns.join(","));
    for (const filter of view.filters) {
      query.append("filter", `${filter.column}:${filter.op}:${filter.value}`);
    }
    if (view.sort) {
      query.set("sort", view.sort.column);
      set("dir", view.sort.desc ? "desc" : null);
    }
  }
  if (view.view === "chart") {
    set("symbols", view.symbols.join(","));
    set("symbol", view.symbol);
    set("from", view.from);
    set("to", view.to);
  }
  if (view.view === "sql") {
    set("symbols", view.symbols.join(","));
    set("from", view.from);
    set("to", view.to);
    set("sql", view.sql);
  }
  if (view.view !== "chart" && view.page > 1) {
    query.set("page", String(view.page));
  }
  set("facts", view.factsHidden ? "hidden" : null);
  const text = query.toString().replaceAll("%2C", ",").replaceAll("%3A", ":");
  return `/research/datasets/${encodeURIComponent(id)}${text ? `?${text}` : ""}`;
}
