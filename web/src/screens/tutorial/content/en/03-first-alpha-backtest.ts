import type { TutorialLesson } from "../types";

export const lesson03FirstAlphaBacktest: TutorialLesson = {
  id: "03-first-alpha-backtest",
  order: 3,
  title: "Your first backtest: from a dataset and a first alpha to reading the results",
  summary:
    "A hands-on walk: prepare data in Datasets and the OHLCV store, write an alpha with the Python API, run a backtest in the CLI and in the app, and read a run report in detail.",
  level: "basic",
  topic: "usage",
  readMinutes: 16,
  keyTerms: [
    "vth data sample",
    "vth data inspect",
    "vth data download",
    "vth ohlcv sync",
    "vth backtest",
    "Alpha",
    "register_alpha",
    "equity curve",
    "MetricsGrid",
    "RiskPanel",
    "Runs",
    "Alpha page",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Prepare the data: download a dataset and sync it into the OHLCV store",
    },
    {
      kind: "paragraph",
      text: "To start researching a strategy, the first step is always to have clean historical data in a standard shape. Vector Trading Harness can download data straight from exchanges, or make random sample data for tests.",
    },
    {
      kind: "code",
      language: "bash",
      title: "CLI commands that prepare historical data",
      code: `# 1. Make a synthetic sample dataset (saved by default as data/sample_panel.parquet, dataset id 'sample_panel')
vth data sample

# 2. Check the schema, the row count and the time range of a Parquet file (by path) or look at it by dataset id
vth data inspect data/sample_panel.parquet
vth data show sample_panel

# 3. Or download real data from Binance Spot (market spot-usdt, 1-day bars); install the plugin of the source once
vth plugins install equitysi/binance-market-data
vth data download --source binance --market spot-usdt --symbols BTCUSDT,ETHUSDT,SOLUSDT --interval 1d --id crypto_1d

# 4. Sync the downloaded datasets into the shared OHLCV store
vth ohlcv sync

# 5. Check the catalog of bars that are ready to query
vth ohlcv catalog`,
    },
    {
      kind: "paragraph",
      text: "In the app you can do the same: open the Datasets page (/research/datasets), press 'Download data' (it opens /research/datasets/download), choose a data source (Binance, DNSE, Vietnam, Yahoo), enter the list of symbols and press Download. The progress shows live through the job stream (SSE). Then, in the Storage panel of the Datasets page (/research/datasets?panel=storage), press 'Sync datasets' to put all the bars in the shared store.",
    },
    {
      kind: "heading",
      text: "2. Write your first alpha with the Python API",
    },
    {
      kind: "paragraph",
      text: "In Vector Trading Harness an alpha strategy is a plain Python function marked with the @register_alpha decorator. Its first argument is a DataFrame (a wrapper around the Rust Polars one, not pandas) and it returns a Series of target weights, one per asset.",
    },
    {
      kind: "code",
      language: "python",
      title: "The full source of the sample_momentum.py strategy",
      code: `"""Sample Cross-Sectional Momentum Alpha Strategy."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="sample_momentum",
    description="Cross-sectional momentum filtered by 50-day EMA trend and RSI",
)
def sample_momentum(
    df: DataFrame,
    lookback: int = 20,
    ema_span: int = 50,
    rsi_max: float = 70.0,
    top_pct: float = 0.20,
) -> Series:
    # 1. Trend filter: the close is above the 50-session EMA
    trend = df["close"] > ta.ts_ema(df["close"], span=ema_span)

    # 2. Overbought filter: the 14-session RSI is below 70
    rsi = ta.ts_rsi(df["close"], period=14)
    not_overbought = rsi < rsi_max

    # 3. Percentage momentum over the lookback window
    mom = df["close"].pct_change(lookback)

    # 4. Cross-sectional ranking among the assets in the basket
    ranks = ta.cs_rank(mom)

    # 5. Go long the top quantile that meets the conditions
    long_condition = (ranks >= (1.0 - top_pct)) & trend & not_overbought
    return long_condition * 1.0`,
    },
    {
      kind: "bullets",
      items: [
        "ta.ts_ema(Series, span=N): the exponential moving average over time (time-series EMA).",
        "ta.ts_rsi(Series, period=N): the relative strength index (RSI), computed causally.",
        "ta.cs_rank(Series): the relative rank (from 0.0 to 1.0) among all assets at the same bar time.",
        "df['close'].pct_change(lookback): the change in price over the last N bars, as a ratio.",
      ],
    },
    {
      kind: "heading",
      text: "3. Run a backtest in the CLI (vth backtest)",
    },
    {
      kind: "paragraph",
      text: "You can run a backtest right away from a terminal, at the full speed of the Rust engine:",
    },
    {
      kind: "code",
      language: "bash",
      title: "Backtest commands in practice",
      code: `# Run a backtest with an alpha registered in alphas/ and a dataset id in data/
vth backtest --alpha sample_momentum --dataset sample_panel --profile binance_spot

# Run straight from a Python file (--source / -s) and override parameters with --param / -P
vth backtest --source alphas/sample_momentum.py \\
  --dataset sample_panel \\
  --profile binance_spot \\
  --param lookback=30 \\
  --param rsi_max=65.0 \\
  --from 2024-01-01 \\
  --to 2024-12-31

# Print the report as standard JSON to feed a CI/CD pipeline
vth backtest --alpha sample_momentum --dataset sample_panel --profile binance_spot --json`,
    },
    {
      kind: "heading",
      text: "4. Working on the alpha page and setting up the RiskPanel",
    },
    {
      kind: "paragraph",
      text: "When you open a strategy from the Alphas list (/research/alphas) you reach its page (/research/alphas/:name, for example /research/alphas/sample_momentum) with the tabs Results, Setup, Optimize and Code, a full graphical place to work:",
    },
    {
      kind: "bullets",
      items: [
        "Code editor: view and edit the Python source in place, with suggestions as you type and syntax checking (linting).",
        "Parameters found for you: the app reads the function signature (the type annotations) of the alpha and shows number fields such as lookback, ema_span and rsi_max.",
        "Risk limits in the RiskPanel: set the guards that protect the account before the order goes to the simulation engine.",
      ],
    },
    {
      kind: "table",
      headers: ["RiskPanel field", "Values", "What the guard does"],
      rows: [
        [
          "position_mode",
          "LONG_ONLY, SHORT_ONLY, LONG_SHORT, LONG_SHORT_BALANCED",
          "Sets which directions a position may take. For example, LONG_ONLY stops short selling completely.",
        ],
        [
          "max_gross_leverage",
          "1.0 (no leverage), 2.0, 3.0...",
          "Caps the total gross leverage of the whole portfolio.",
        ],
        [
          "stop_loss_pct",
          "For example 3.0%",
          "Cuts a position when its loss passes this share of the entry price.",
        ],
        [
          "take_profit_pct",
          "For example 8.0%",
          "Takes profit when a position reaches the target return.",
        ],
        [
          "trailing_stop_pct",
          "For example 2.5%",
          "A trailing stop (a stop-loss that follows the price): it trails the best price reached since the position opened.",
        ],
        [
          "max_portfolio_dd_pct",
          "For example 15.0%",
          "An emergency brake: when the drawdown of the whole portfolio reaches this level, close everything and stop running.",
        ],
        [
          "daily_loss_limit_pct",
          "For example 4.0%",
          "Caps the loss in one trading day; if it is reached, trading pauses until the next session.",
        ],
      ],
    },
    {
      kind: "heading",
      text: "5. Reading the results: Runs, the equity curve and the MetricsGrid",
    },
    {
      kind: "paragraph",
      text: "Each finished backtest is saved as a Run record in the history (the page /research/runs). Open one Run (/research/runs/:id) and you can look closely at everything the strategy did:",
    },
    {
      kind: "bullets",
      items: [
        "The equity curve: the growth of net asset value over time, with an area chart of the drawdown at each moment against the highest equity so far (the high watermark).",
        "The MetricsGrid: a clear table of 19 performance measures, among them Total return, CAGR, Annual Volatility, Sharpe ratio, Sortino ratio, Max drawdown, Calmar ratio, VaR 95, Win rate (win_rate), Profit factor, the Win/Loss ratio, Turnover, Gross/Net exposure and Fees paid.",
        "Fills and trades: inspect each round-trip trade (when it bought, when it sold, the size, the entry and exit price, the PnL and the fees paid), simulated against the order book.",
      ],
    },
    {
      kind: "callout",
      tone: "tip",
      title: "A rule of thumb for a first look at a strategy",
      text: "As a heuristic rule of thumb (not a hard standard of the platform), a backtest is usually thought worth a look when the Sharpe ratio is above 1.5, the Profit factor above 1.8, the Max drawdown below 20%, and there are enough round trips (more than 100) to be statistically meaningful.",
    },
    {
      kind: "terms",
      items: [
        {
          term: "register_alpha",
          meaning: "The decorator of the Python API that registers the signal function and the metadata of an alpha.",
        },
        {
          term: "equity curve",
          meaning: "The curve of the total net asset value of the account over the whole backtest.",
        },
        {
          term: "MetricsGrid",
          meaning: "The part of the interface that shows the 19 standard performance and risk measures.",
        },
        {
          term: "RiskPanel",
          meaning: "The panel for the risk rules of an account (leverage, stop-loss, take-profit, trailing stop, maximum drawdown).",
        },
        {
          term: "Runs",
          meaning: "The page that keeps and compares the history of backtest, check and optimize runs and their artifacts.",
        },
      ],
    },
  ],
};
