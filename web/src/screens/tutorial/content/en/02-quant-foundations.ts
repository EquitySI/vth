import type { TutorialLesson } from "../types";

export const lesson02QuantFoundations: TutorialLesson = {
  id: "02-quant-foundations",
  order: 2,
  title: "Quant trading basics: bar-based simulation, causality and performance metrics",
  summary:
    "The quant way of thinking in bars, the causality rule that guards against look-ahead bias, how orders are filled, and the metrics you must know to judge a strategy.",
  level: "basic",
  topic: "quant",
  readMinutes: 15,
  keyTerms: [
    "OHLCV",
    "bar",
    "causal",
    "look-ahead bias",
    "position",
    "exposure",
    "slippage",
    "commission",
    "market order",
    "limit order",
    "Sharpe ratio",
    "Sortino ratio",
    "Calmar ratio",
    "win_rate",
    "profit factor",
    "max drawdown",
    "CAGR",
    "volatility",
    "turnover",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. What bar-based quant trading is",
    },
    {
      kind: "paragraph",
      text: "In quant trading, the continuous stream of prices (ticks) is usually gathered into bars of a fixed length of time (1m, 5m, 1h, 1d). A bar has the OHLCV shape, five basic fields: Open (the first price), High (the highest price), Low (the lowest price), Close (the last price) and Volume (the amount traded in the bar).",
    },
    {
      kind: "callout",
      tone: "example",
      title: "How time is written in Vector Trading Harness",
      text: "Every datetime in Vector Trading Harness is in UTC and always stands for the moment a bar CLOSES (the bar close timestamp). For example, a one-hour bar stamped 10:00:00Z holds every trade from 09:00:00.000Z up to 10:00:00.000Z.",
    },
    {
      kind: "heading",
      text: "2. Causality and the danger of look-ahead bias",
    },
    {
      kind: "paragraph",
      text: "One of the most common and most costly mistakes of a new quant researcher is look-ahead bias: information from the future leaks into the moment of a decision. When an algorithm reads the future by accident, the backtest shows a beautiful profit curve, and the same algorithm loses money as soon as it trades live.",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness sets two causality rules that the Rust core enforces:",
    },
    {
      kind: "bullets",
      items: [
        "Causal operators: never compute statistics over a whole column (a z-score over the whole history, or the minimum and maximum of a whole year). Every indicator in the vector_trading.ta library works on a rolling window (looking back) or cross-sectionally (across assets, one bar at a time).",
        "Next-bar execution: when bar t closes at time T, the alpha signal is computed from data up to T. An order can only enter the market and fill at the next bar (t + 1), at its Open price or its real price.",
      ],
    },
    {
      kind: "callout",
      tone: "warning",
      title: "Rule 5 of the Vector Trading Harness review",
      text: "Never use whole-column statistics such as df['close'].mean(), or two-sided filters (centered moving averages, the Savitzky-Golay filter). Every calculation must look only backward.",
    },
    {
      kind: "heading",
      text: "3. Fills, fees and slippage",
    },
    {
      kind: "paragraph",
      text: "An honest backtest never assumes that every order fills at once at the Close price and for free. In real markets, friction has a large effect on the result of a portfolio:",
    },
    {
      kind: "table",
      headers: ["Concept", "What it means in quant trading", "How Vector Trading Harness simulates it"],
      rows: [
        [
          "market order",
          "An order that accepts the best price the other side offers right now.",
          "Fills at the Open of the next bar, and pays the whole spread and the slippage that grows with size.",
        ],
        [
          "limit order",
          "An order that fills only if the market touches or passes a price set in advance.",
          "Fills only when the [Low, High] range of the next bar contains the limit price.",
        ],
        [
          "slippage",
          "The gap between the price expected when the order was sent and the price it really filled at, because market depth is limited.",
          "Modelled as a linear or quadratic function, or as a market impact model (the square-root law) based on size.",
        ],
        [
          "commission",
          "The fee paid to the exchange and the broker on the value of each trade.",
          "Taken straight from the cash balance of the portfolio ledger after each fill.",
        ],
      ],
    },
    {
      kind: "heading",
      text: "4. Managing positions: position, exposure and leverage",
    },
    {
      kind: "paragraph",
      text: "The output of an alpha function in Vector Trading Harness is a Series of target weights, one per asset. From these weights the system works out how many contracts or shares to trade to rebalance:",
    },
    {
      kind: "bullets",
      items: [
        "Position: the amount of an asset you hold (positive is Long, a purchase that expects a rise; negative is Short, a sale that expects a fall).",
        "Gross exposure: the sum of the absolute sizes of the whole portfolio (|Long| + |Short|) divided by equity. A total above 1.0 means the strategy uses leverage.",
        "Net exposure: the net position value (Long - Short) divided by equity. It shows how sensitive the portfolio is to the market's general direction (Beta).",
        "Turnover: the total value traded to rebalance over a period, divided by the size of the portfolio. High turnover means high commission and slippage costs.",
      ],
    },
    {
      kind: "heading",
      text: "5. The core performance and risk metrics",
    },
    {
      kind: "paragraph",
      text: "To judge whether a quant strategy is fit for real money, professional funds do not look only at total return: they look at the return against the risk taken. The thresholds in the table below are heuristic rules of thumb that are common in the industry, not fixed limits or a guarantee of the platform; the real threshold always depends on the market, the time frame and the appetite for risk.",
    },
    {
      kind: "table",
      headers: ["Metric", "Formula / definition", "Rule-of-thumb threshold (heuristic)", "What it means"],
      rows: [
        [
          "Sharpe ratio",
          "(Average return - risk-free rate) / Annual Volatility",
          "Reference: > 1.5 (good), > 2.0 (excellent)",
          "Return earned per unit of total volatility risk.",
        ],
        [
          "Sortino ratio",
          "(Return - risk-free rate) / Downside Volatility",
          "Reference: > 2.0",
          "Punishes only the sessions that fall and lose money, not the sessions that jump up.",
        ],
        [
          "Calmar ratio",
          "CAGR / Max Drawdown",
          "Reference: > 1.5",
          "Compound annual growth against the largest fall the account has seen.",
        ],
        [
          "max drawdown (MDD)",
          "The largest % fall from the highest equity peak to the deepest trough",
          "Reference: < 15% - 20%",
          "How much loss the investor can bear, and the limit before risk forces a liquidation.",
        ],
        [
          "win_rate (win rate)",
          "Profitable trades / all trades",
          "Reference: > 40% (trend), > 60% (mean reversion)",
          "The share of trades that guessed the direction of the market right.",
        ],
        [
          "profit factor",
          "Total profit of the winning trades / total loss of the losing trades",
          "Reference: > 1.5 (workable), > 2.0 (durable)",
          "How much profit the strategy earns back for each unit of loss.",
        ],
        [
          "CAGR",
          "Compound Annual Growth Rate",
          "Reference: > 20% - 30%",
          "The average yearly growth rate, with the effect of compounding included.",
        ],
        [
          "volatility",
          "The annualized standard deviation of returns",
          "Depends on the risk profile",
          "How wide and how uneven the swings of the equity curve are.",
        ],
      ],
    },
    {
      kind: "callout",
      tone: "tip",
      title: "The win_rate and profit factor paradox",
      text: "A trend-following strategy can have a win_rate of only 35%, but by cutting losses early and letting profits run (as a rule of thumb, a win/loss ratio above 3.0) its profit factor can still pass 2.0 and its Sharpe ratio can be very high. The opposite is very dangerous: a strategy with a 90% win_rate that loses the whole account in one trade (such as selling naked options with no hedge).",
    },
    {
      kind: "terms",
      items: [
        {
          term: "OHLCV",
          meaning: "Bar data made of Open, High, Low, Close and Volume over a standard period.",
        },
        {
          term: "look-ahead bias",
          meaning: "The error of future data leaking into a signal calculated at the present time.",
        },
        {
          term: "Sharpe ratio",
          meaning: "A ratio that measures excess return against annualized volatility risk.",
        },
        {
          term: "Sortino ratio",
          meaning: "A ratio that punishes only the standard deviation of negative returns (downside deviation).",
        },
        {
          term: "Calmar ratio",
          meaning: "The ratio of the compound annual growth rate (CAGR) to the maximum drawdown.",
        },
        {
          term: "max drawdown",
          meaning: "The largest percentage fall from the highest equity peak to the deepest trough in a backtest.",
        },
        {
          term: "profit factor",
          meaning: "The ratio of the total profit earned to the total loss suffered over all trades.",
        },
        {
          term: "turnover",
          meaning: "The rate at which assets turn over: the total volume traded divided by the size of capital.",
        },
      ],
    },
  ],
};
