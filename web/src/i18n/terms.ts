// Words a Vietnamese trader or quant writes in the original. The completeness check does not count them as
// missing; a translation keeps them as they are. Lower case; matched as whole words, whatever the case.

export const TERMS: readonly string[] = [
  // research
  "alpha", "alphas", "backtest", "backtests", "holdout", "in-sample", "out-of-sample", "walk-forward", "dataset",
  "sharpe", "sortino", "calmar", "mdd", "drawdown", "turnover", "slippage", "ic", "ir", "icir", "pnl", "p&l", "roi",
  "cagr", "var", "cvar", "beta", "benchmark", "fold", "seed", "lookback",
  // markets and trading
  "paper", "live", "sandbox", "spot", "perpetual", "perp", "futures", "swap", "funding", "margin", "leverage",
  "long", "short", "maker", "taker", "bid", "ask", "spread", "tick", "bar", "bars", "ohlcv", "token", "broker",
  "symbol", "bps", "halt",
  // the product and the machine
  "bot", "bots", "bot dock", "chat", "agent", "agent dock", "plugin", "plugins", "prompt", "model", "engine", "sql", "csv", "worker", "workers",
  "json", "parquet", "python", "api", "url", "id", "ids", "pc", "token", "qr", "tailscale", "wi-fi", "internet",
  "email", "telegram", "webhook", "cron", "log", "logs", "ok", "ctrl", "cmd", "esc", "enter", "tab", "shift",
  "linux", "macos", "windows", "android", "ios", "iphone", "claude", "codex", "vector trading", "vth", "mcp",
  // names of programs and algorithms
  "english", "agy", "devin", "grok", "omp", "omp-fast", "opencode", "pi", "qwen", "sonnet", "iceberg", "sniper", "stealth",
  "opportunistic",
  // units
  "utc", "usd", "usdt", "usdc", "btc", "eth", "vnd", "kb", "mb", "gb", "ms", "px", "min", "h", "d", "s", "m",
];
