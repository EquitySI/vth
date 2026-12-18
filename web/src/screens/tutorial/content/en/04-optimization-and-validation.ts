import type { TutorialLesson } from "../types";

export const lesson04OptimizationAndValidation: TutorialLesson = {
  id: "04-optimization-and-validation",
  order: 4,
  title: "Optimizing and validating a strategy: grid search, walk-forward and how to avoid overfitting",
  summary:
    "The scientific way to tune alpha parameters: splitting in-sample from out-of-sample, walk-forward validation, spotting overfitting and survivorship bias, and reading sensitivity on a heatmap.",
  level: "intermediate",
  topic: "quant",
  readMinutes: 18,
  keyTerms: [
    "grid search",
    "in-sample",
    "out-of-sample",
    "walk-forward",
    "overfitting",
    "survivorship bias",
    "Optimize",
    "vth optimize",
    "Heatmap",
    "objective",
    "constraint",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. The danger of optimizing: the overfitting trap in quant research",
    },
    {
      kind: "paragraph",
      text: "In data science and quantitative finance, overfitting (also called curve fitting) is the first reason that backtests with extraordinary profits collapse as soon as they meet real trading. When a researcher tries hundreds of parameter sets on the same data, the algorithm 'memorizes' the random noise of the past instead of finding a real economic rule.",
    },
    {
      kind: "table",
      headers: ["Bias", "How the error arises", "What it causes", "How Vector Trading Harness guards against it"],
      rows: [
        [
          "overfitting (curve fitting)",
          "Too many parameters are tried on the same closed data, and the best-scoring set is picked blindly.",
          "The strategy does very badly on new data (out-of-sample decay).",
          "A separate out-of-sample set is required, walk-forward is applied, and the flatness of the parameter surface is checked on a Heatmap.",
        ],
        [
          "survivorship bias",
          "Only the stocks or tokens that still trade today are chosen to backtest the last 5 years.",
          "The companies that failed and the tokens that collapsed are left out, which inflates backtest returns many times over.",
          "Use a historical universe table that counts the date of delisting (delisted assets) and point-in-time constituent lists.",
        ],
        [
          "look-ahead bias",
          "Information that had not yet happened at time t is used to decide to buy or sell at t.",
          "Profit that does not exist; it cannot be filled in real life.",
          "Causal operators and the next-bar execution rule are enforced in vt-core.",
        ],
      ],
    },
    {
      kind: "heading",
      text: "2. Splitting the data: in-sample against out-of-sample",
    },
    {
      kind: "paragraph",
      text: "To test whether a strategy holds up, the historical data must be split into two independent periods:",
    },
    {
      kind: "bullets",
      items: [
        "In-sample (the train set): the period used to search for and tune the best parameters (for example the first 70% of the data).",
        "Out-of-sample (the test set): a period that is completely 'blind' to the optimizer (the last 30%). The parameters chosen in-sample are run on the out-of-sample period without changing any value.",
      ],
    },
    {
      kind: "paragraph",
      text: "As a heuristic rule of thumb, if the out-of-sample performance (such as the Sharpe ratio or the CAGR) stays the same or falls by no more than 20-30% from the in-sample one, the strategy is usually more trustworthy. On the other hand, if the in-sample Sharpe ratio reaches 3.0 but the out-of-sample one is negative or near 0, the strategy has most likely been overfitted.",
    },
    {
      kind: "heading",
      text: "3. Walk-forward validation",
    },
    {
      kind: "paragraph",
      text: "Financial markets move through different regimes: strongly trending, ranging, or highly volatile and chaotic. The walk-forward method copies how a fund manager really works: it keeps sliding the time window forward.",
    },
    {
      kind: "bullets",
      items: [
        "Stage 1: optimize on Year 1 (in-sample), then trade Q1 of Year 2 (out-of-sample).",
        "Stage 2: optimize from the start of Year 1 to the end of Q1 of Year 2, then trade Q2 of Year 2.",
        "Join the out-of-sample results of all the slices into one honest walk-forward equity curve.",
      ],
    },
    {
      kind: "heading",
      text: "4. Running a grid search with vth optimize",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness has a fast search of the parameter space in the vth optimize command. You declare the grid of each parameter with repeated --grid (-g) flags, in the form name=8..16:2 or name=[1,2,3], choose the objective function (--objective) and put limits between parameters (--constraint, which may use only the names of the alpha's parameters, never the name of a performance metric such as max_drawdown):",
    },
    {
      kind: "code",
      language: "bash",
      title: "Tuning parameters with vth optimize",
      code: `# Scan the parameters lookback, ema_span and rsi_max to maximize the Sharpe ratio
vth optimize --alpha sample_momentum \\
  --dataset sample_panel \\
  --profile binance_spot \\
  --grid "lookback=[10,20,30]" \\
  --grid "ema_span=[30,50,100]" \\
  --grid "rsi_max=60..80:10" \\
  --objective sharpe_ratio \\
  --test-frac 0.3 \\
  --min-trades 15

# Run from a source file (--source) with a --constraint that names only alpha parameters (for example lookback < ema_span)
vth optimize --source alphas/sample_momentum.py \\
  --dataset sample_panel \\
  --profile binance_spot \\
  --grid "lookback=10..30:5" \\
  --grid "ema_span=[20,30,50]" \\
  --grid "top_pct=[0.1,0.2,0.3]" \\
  --constraint "lookback < ema_span" \\
  --objective calmar_ratio \\
  --test-frac 0.25`,
    },
    {
      kind: "table",
      headers: ["Objective", "What it maximizes", "When it fits"],
      rows: [
        ["sharpe_ratio", "Return against the total volatility", "Multi-asset strategies and balanced portfolios."],
        ["sortino_ratio", "Return per unit of downside risk", "Short-selling strategies or derivatives trading."],
        ["calmar_ratio", "CAGR / Max Drawdown", "Long-term trend-following strategies."],
        ["profit_factor", "Total profit / total loss", "Strategies that trade at a medium to high frequency."],
        ["win_rate", "The share of winning trades", "Mean reversion or arbitrage strategies."],
      ],
    },
    {
      kind: "heading",
      text: "5. Reading the sensitivity surface on a heatmap",
    },
    {
      kind: "paragraph",
      text: "On the Optimize page (/research/optimize) the result of a grid search is drawn as a two-dimensional Heatmap between any two parameters.",
    },
    {
      kind: "bullets",
      items: [
        "Look for a robust plateau: an area of an even, strong colour means that nearby parameter values all give good results. It is a sign of a strategy that generalizes and survives a change in market conditions.",
        "Beware of an isolated sharp peak: if at lookback=20 the Sharpe ratio jumps to 2.8, but at lookback=19 and lookback=21 it falls to 0.4, that is a classic sign of overfitting. Never pick such a peak to trade real money.",
      ],
    },
    {
      kind: "callout",
      tone: "warning",
      title: "How to choose the final parameters",
      text: "Do not choose the first-ranked set (Rank 1) just because its in-sample score is the highest. Choose a set in the middle of a robust plateau, with the smallest out-of-sample decay and a number of trades above the statistical threshold.",
    },
    {
      kind: "terms",
      items: [
        {
          term: "grid search",
          meaning: "An exhaustive search for the best parameters that tries every combination defined in advance.",
        },
        {
          term: "in-sample",
          meaning: "The data used to train the strategy and tune its parameters.",
        },
        {
          term: "out-of-sample",
          meaning: "A separate set of data that never appeared during optimization, used to check real reliability.",
        },
        {
          term: "walk-forward",
          meaning: "A validation that keeps sliding in-sample and out-of-sample windows along the timeline.",
        },
        {
          term: "overfitting",
          meaning: "A model fitting the noise of past data so closely that it loses the power to forecast the future.",
        },
        {
          term: "survivorship bias",
          meaning: "The error of choosing only the assets that still exist today and leaving out those that were delisted.",
        },
        {
          term: "Heatmap",
          meaning: "A heat chart of the surface between two scanned parameters and the objective to optimize.",
        },
      ],
    },
  ],
};
