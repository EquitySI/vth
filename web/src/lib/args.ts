export interface BacktestRequest {
  alpha?: string;
  strategy?: string;
  profile?: string;
  data?: string;
  params?: Record<string, unknown>;
  cash?: number;
  fillAt?: "next_open" | "next_close";
  slippageBps?: number;
  maxVolumePct?: number;
  risk?: Record<string, unknown>;
  compare?: boolean;
  benchmark?: string;
  noCheck?: boolean;
  startDate?: string;
  endDate?: string;
  interval?: string;
}

export interface OptimizeRequest {
  alpha?: string;
  profile?: string;
  data?: string;
  grid?: Record<string, unknown>;
  constraint?: string;
  objective?: string;
  minTrades?: number;
  splitFrac?: number;
  splitDate?: string;
  noSplit?: boolean;
  maxCombos?: number;
  jobs?: number;
}

export interface CheckRequest {
  alpha?: string;
  data?: string;
  params?: Record<string, unknown>;
}

export interface DataFetchRequest {
  name: string;
  symbols: string[];
  interval: string;
  from: string;
  to: string;
}

export interface DataRefreshRequest {
  name: string;
}

export class ValidationError extends Error {
  field?: string;
  constructor(message: string, field?: string) {
    super(message);
    this.name = "ValidationError";
    this.field = field;
  }
}

export function validateIdentifier(val: unknown, name: string): string {
  if (typeof val !== "string" || !val.trim()) {
    throw new ValidationError(`${name} is required and must be a string`, name);
  }
  const clean = val.trim();
  if (!/^[a-zA-Z0-9_]+$/.test(clean)) {
    throw new ValidationError(`${name} must contain only alphanumeric characters and underscores`, name);
  }
  return clean;
}

export function validateDatasetName(val: unknown): string {
  if (typeof val !== "string" || !val.trim()) {
    throw new ValidationError("Dataset name is required", "name");
  }
  const clean = val.trim();
  if (!/^[a-z0-9_]{1,64}$/.test(clean)) {
    throw new ValidationError("Dataset name must match ^[a-z0-9_]{1,64}$", "name");
  }
  return clean;
}

export function validateSymbol(val: unknown): string {
  if (typeof val !== "string" || !val.trim()) {
    throw new ValidationError("Symbol must be a non-empty string", "symbol");
  }
  const clean = val.trim().toUpperCase();
  if (!/^[A-Z0-9]{2,20}$/.test(clean)) {
    throw new ValidationError(`Invalid symbol format: ${clean}`, "symbol");
  }
  return clean;
}

const ALLOWED_INTERVALS = new Set([
  "1m", "3m", "5m", "15m", "30m",
  "1h", "2h", "4h", "6h", "8h", "12h",
  "1d", "3d", "1w", "1M"
]);

export function validateInterval(val: unknown): string {
  if (typeof val !== "string" || !ALLOWED_INTERVALS.has(val.trim())) {
    throw new ValidationError(`Interval must be one of: ${Array.from(ALLOWED_INTERVALS).join(", ")}`, "interval");
  }
  return val.trim();
}

export function validateIsoDate(val: unknown, name: string): string {
  if (typeof val !== "string" || !val.trim()) {
    throw new ValidationError(`${name} must be a valid date string`, name);
  }
  const d = new Date(val.trim());
  if (isNaN(d.getTime())) {
    throw new ValidationError(`${name} must be a valid ISO 8601 date`, name);
  }
  return d.toISOString();
}

export function buildBacktestArgs(req: BacktestRequest): string[] {
  const args: string[] = ["backtest"];

  if (req.alpha) {
    args.push("-a", validateIdentifier(req.alpha, "alpha"));
  } else {
    throw new ValidationError("Alpha name is required", "alpha");
  }

  if (req.profile) {
    args.push("-p", validateIdentifier(req.profile, "profile"));
  }

  if (req.data) {
    if (req.data.includes("..")) {
      throw new ValidationError("Data path cannot contain directory traversal", "data");
    }
    args.push("-d", req.data);
  }

  if (req.cash && req.cash > 0) {
    args.push("--cash", String(req.cash));
  }

  if (req.fillAt) {
    if (req.fillAt !== "next_open" && req.fillAt !== "next_close") {
      throw new ValidationError("Fill mode must be next_open or next_close", "fillAt");
    }
    args.push("--fill-at", req.fillAt);
  }

  if (typeof req.slippageBps === "number") {
    args.push("--slippage-bps", String(req.slippageBps));
  }

  if (typeof req.maxVolumePct === "number") {
    args.push("--max-volume-pct", String(req.maxVolumePct));
  }

  if (req.params && typeof req.params === "object") {
    for (const [key, val] of Object.entries(req.params)) {
      validateIdentifier(key, "param_key");
      args.push("--set", `${key}=${val}`);
    }
  }

  if (req.compare) {
    args.push("--compare");
  }

  if (req.benchmark) {
    args.push("--benchmark", req.benchmark);
  }

  if (req.noCheck) {
    args.push("--no-check");
  }

  if (req.startDate) {
    args.push("--start", req.startDate);
  }
  if (req.endDate) {
    args.push("--end", req.endDate);
  }
  if (req.interval) {
    args.push("--interval", validateInterval(req.interval));
  }

  return args;
}

export function buildOptimizeArgs(req: OptimizeRequest): string[] {
  const args: string[] = ["optimize"];

  if (req.alpha) {
    args.push("-a", validateIdentifier(req.alpha, "alpha"));
  } else {
    throw new ValidationError("Alpha name is required", "alpha");
  }

  if (req.profile) {
    args.push("-p", validateIdentifier(req.profile, "profile"));
  }

  if (req.data) {
    if (req.data.includes("..")) {
      throw new ValidationError("Data path cannot contain directory traversal", "data");
    }
    args.push("-d", req.data);
  }

  if (req.grid && typeof req.grid === "object") {
    for (const [key, val] of Object.entries(req.grid)) {
      validateIdentifier(key, "grid_param");
      args.push("-g", `${key}=${val}`);
    }
  }

  if (req.constraint) {
    args.push("--constraint", req.constraint);
  }

  if (req.objective) {
    args.push("-o", validateIdentifier(req.objective, "objective"));
  }

  if (typeof req.minTrades === "number") {
    args.push("--min-trades", String(req.minTrades));
  }

  if (req.noSplit) {
    args.push("--no-split");
  } else if (typeof req.splitFrac === "number") {
    args.push("--test-frac", String(req.splitFrac));
  } else if (req.splitDate) {
    args.push("--test-start", req.splitDate);
  }

  if (typeof req.maxCombos === "number") {
    args.push("--max-combos", String(req.maxCombos));
  }

  if (typeof req.jobs === "number") {
    args.push("-j", String(req.jobs));
  }

  return args;
}

export function buildCheckArgs(req: CheckRequest): string[] {
  const args: string[] = ["check"];
  if (req.alpha) {
    args.push("-a", validateIdentifier(req.alpha, "alpha"));
  } else {
    throw new ValidationError("Alpha name is required", "alpha");
  }

  if (req.data) {
    if (req.data.includes("..")) {
      throw new ValidationError("Data path cannot contain directory traversal", "data");
    }
    args.push("-d", req.data);
  }

  if (req.params && typeof req.params === "object") {
    for (const [key, val] of Object.entries(req.params)) {
      validateIdentifier(key, "param_key");
      args.push("--set", `${key}=${val}`);
    }
  }

  return args;
}

export function buildDataFetchArgs(req: DataFetchRequest): string[] {
  const name = validateDatasetName(req.name);
  if (!Array.isArray(req.symbols) || req.symbols.length === 0 || req.symbols.length > 50) {
    throw new ValidationError("Symbols must be a list of 1 to 50 items", "symbols");
  }
  const cleanSymbols = req.symbols.map(s => validateSymbol(s));
  const interval = validateInterval(req.interval);
  const from = validateIsoDate(req.from, "from");
  const to = validateIsoDate(req.to, "to");

  if (new Date(from).getTime() >= new Date(to).getTime()) {
    throw new ValidationError("Start date must be earlier than end date", "from");
  }

  return [
    "data",
    "fetch",
    "binance",
    "--name",
    name,
    "--symbols",
    cleanSymbols.join(","),
    "--interval",
    interval,
    "--start",
    from,
    "--end",
    to,
  ];
}

export function buildDataRefreshArgs(req: DataRefreshRequest): string[] {
  const name = validateDatasetName(req.name);
  return ["data", "refresh", name];
}
