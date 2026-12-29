import type { TutorialLesson } from "../types";

export const lesson05PaperConnectorsExecution: TutorialLesson = {
  id: "05-paper-connectors-execution",
  order: 5,
  title: "From paper trading to an exchange: connectors, risk guards and execution algorithms",
  summary:
    "Move safely from a backtest to paper trading and live trading: set up connectors (Binance, OKX, DNSE, SSI), the sandbox and live halves, how credentials are kept safe, the kill switch, and execution algorithms (market and limit built in; TWAP, VWAP and best-bid-ask from plugins).",
  level: "intermediate",
  topic: "usage",
  readMinutes: 20,
  keyTerms: [
    "paper trading",
    "sandbox",
    "live",
    "Connectors",
    "vth paper",
    "vth connectors",
    "vth exec run",
    "tick size",
    "lot size",
    "min notional",
    "TWAP",
    "VWAP",
    "best-bid-ask",
    "spread",
    "touch",
    "join",
    "take",
    "GTC",
    "IOC",
    "FOK",
    "kill switch",
    "halt",
    "circuit breaker",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. A safe three-step road to deployment",
    },
    {
      kind: "paragraph",
      text: "In quantitative risk management, a strategy must go through three strict steps on its way from simulation to real money:",
    },
    {
      kind: "bullets",
      items: [
        "Step 1 - Backtest: simulate on static (closed) historical data. It checks the mathematical logic and the statistics.",
        "Step 2 - Paper trading: run the strategy on a real-time feed, make signals and place virtual orders (mock fills) with the delay and the order book of the real exchange, without real money.",
        "Step 3 - Live execution: connect a real exchange account through a connector with risk guards, send plain market and limit orders, and use an order-splitting algorithm from a plugin (TWAP, VWAP, best-bid-ask) to lower the cost of execution.",
      ],
    },
    {
      kind: "heading",
      text: "2. Running paper trading with vth paper and the Runs page",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness has a complete paper trading engine. When you start a paper session, the system connects to a live market data feed, computes the alpha function again each time a new bar closes, and records every trading decision in tables you can watch.",
    },
    {
      kind: "code",
      language: "bash",
      title: "Commands that control paper trading",
      code: `# Start a paper session on a dataset kept up to date by 'vth data live' (--max-order-value is required)
vth paper start --alpha sample_momentum --feed dataset:crypto_1d:follow --profile binance_spot --initial-cash 10000 --max-order-value 2000

# Or start straight on a live feed from a data source (live:SOURCE:MARKET:SYMBOLS[:INTERVAL]);
# binance is in the plugin equitysi/binance-market-data
vth paper start --alpha sample_momentum --feed live:binance:spot-usdt:BTCUSDT,ETHUSDT:1m --profile binance_spot --initial-cash 10000 --max-order-value 2000

# Check the state of the paper session
vth paper status

# Read the history table of equity
vth paper table equity --limit 50

# See the virtual fills
vth paper table fills --limit 20

# Pause or resume the session
vth paper pause
vth paper resume

# Stop the session for good and close every open position (--flatten)
vth paper stop --flatten`,
    },
    {
      kind: "paragraph",
      text: "In the Runs list (/research/runs?kind=paper) a paper session has a page of its own, where you can follow the live equity chart, the table of open positions, the list of orders waiting to fill and the history of fills, with quick controls (Pause, Resume, Stop).",
    },
    {
      kind: "heading",
      text: "3. Connectors: the SANDBOX and LIVE halves",
    },
    {
      kind: "paragraph",
      text: "A connector is the adapter between the order format inside Vector Trading Harness and the API protocol of one exchange (it supports crypto exchanges such as Binance and OKX, and Vietnamese brokers such as DNSE and SSI).",
    },
    {
      kind: "paragraph",
      text: "Each account is named {connector}:{account} (for example binance:main or dnse:trading) and belongs to one of two independent environments (halves):",
    },
    {
      kind: "table",
      headers: ["Environment (half)", "Host it connects to", "Nature of the risk", "What it is for"],
      rows: [
        [
          "SANDBOX",
          "The exchange's testnet or demo server (or the flag x-simulated-trading: 1)",
          "No financial risk (virtual money)",
          "Check that the API works, test two-step sign-in (OTP) and the handling of network errors.",
        ],
        [
          "LIVE",
          "The exchange's real trading server (production)",
          "Trades with real assets",
          "Only turned on after the doctor check passes and the risk-acceptance flag is set.",
        ],
      ],
    },
    {
      kind: "callout",
      tone: "info",
      title: "How API credentials are kept safe",
      text: "All secrets (API Key, API Secret, Private Key) are stored with standard AES-GCM encryption at $VT_HOME/connectors/{connector}-{account}.enc with file permissions 0600. The system never writes these keys to a log or shows them on screen or through a public API.",
    },
    {
      kind: "heading",
      text: "4. Checking a connection and the risk guard (kill switch)",
    },
    {
      kind: "paragraph",
      text: "Before any order may reach a real exchange, Vector Trading Harness applies several layers of defence to protect the account from algorithm bugs and unusual market events:",
    },
    {
      kind: "code",
      language: "bash",
      title: "Setting up and turning on a connector safely",
      code: `# 1. Add a new account, with the credentials kept in a secure file
vth connectors add binance --account main --env live --fields-file secrets/binance_live.json

# 2. Run the full diagnosis: network, balance, API permissions and latency
vth connectors doctor binance:main

# 3. Enable the account with strict limits
vth connectors enable binance:main \\
  --max-order-value 2000 \\
  --max-orders-per-day 50 \\
  --max-notional-per-day 20000 \\
  --live \\
  --i-understand-live-risk

# 4. In an emergency: pull the kill switch (halt)
vth connectors halt binance:main --reason "Extreme market volatility or the feed is down"

# 5. Lift the halt when it is safe again
vth connectors resume binance:main`,
    },
    {
      kind: "callout",
      tone: "warning",
      title: "How a halt works: a guard that sits low",
      text: "When an account is halted, a lock file is written to disk. Every new order submit is refused at once by the guard layer, before it touches the network, while cancel requests are still allowed so you can get out of a position.",
    },
    {
      kind: "heading",
      text: "5. Advanced execution algorithms (vth exec run)",
    },
    {
      kind: "paragraph",
      text: "When you trade a large size, sending one parent order to the market would crush the order book and cause huge slippage. The vth exec run command takes the parent order and an algorithm. market and limit are built in and send one order; the other three split the parent order into child slices, and each is in a plugin that you install once:",
    },
    {
      kind: "bullets",
      items: [
        "market: fill the whole size at once at the market price.",
        "limit: place a limit order at a price you set, on the grid of the tick size.",
        "best-bid-ask (plugin equitysi/best-bid-ask): stay at the best bid or the best ask. It has two modes: touch join (a passive order that waits in the queue, with the GTC - Good 'Til Cancelled - time in force) or touch take (actively crossing the spread to hit the other side, with the IOC - Immediate Or Cancel - time in force).",
        "twap (plugin equitysi/twap), Time-Weighted Average Price: split the size to buy or sell into equal slices of time (for example one slice every 5 minutes) to smooth the market impact.",
        "vwap (plugin equitysi/vwap), Volume-Weighted Average Price: spread the size along the historical volume profile of the day, buying more in the hours with deep liquidity and less when liquidity is thin.",
      ],
    },
    {
      kind: "code",
      language: "bash",
      title: "A limit order: a dry run before sending a live order",
      code: `# Step 1: run a simulation first (dry-run is the safe default)
# It plans the order in detail without sending anything to the exchange
vth exec run --account binance:main \\
  --symbol BTCUSDT \\
  --side buy \\
  --qty 0.5 \\
  --algo limit \\
  --limit-price 90000 \\
  --window 2026-11-25T12:00:00Z/2026-11-25T14:00:00Z \\
  --dry-run

# Step 2: run it for real on the live exchange with the --live flag
vth exec run --account binance:main \\
  --symbol BTCUSDT \\
  --side buy \\
  --qty 0.5 \\
  --algo limit \\
  --limit-price 90000 \\
  --window 2026-11-25T12:00:00Z/2026-11-25T14:00:00Z \\
  --live`,
    },
    {
      kind: "code",
      language: "bash",
      title: "Running a TWAP: install its plugin, then a dry run",
      code: `# twap is not built in: install its plugin once
vth plugins install equitysi/twap

# Equal slices, one every 5 minutes; add --live when the plan is right
vth exec run --account binance:main \\
  --symbol BTCUSDT \\
  --side buy \\
  --qty 0.5 \\
  --algo twap \\
  --window 2026-11-25T12:00:00Z/2026-11-25T14:00:00Z \\
  --interval 5m \\
  --dry-run`,
    },
    {
      kind: "table",
      headers: ["Market structure limit", "Technical rule", "How Vector Trading Harness handles it"],
      rows: [
        ["tick size", "The smallest price step an order may use", "Every limit_price is rounded exactly to the tick size; an odd price is never sent."],
        ["lot size (step_size)", "The smallest size step that may be sent", "The total qty and each slice must be an exact multiple of step_size."],
        ["min notional", "The smallest notional value of an order", "Any child slice whose value (price * qty) is below the exchange's min notional is refused."],
      ],
    },
    {
      kind: "terms",
      items: [
        {
          term: "paper trading",
          meaning: "A simulated trading mode on real-time data that uses no real capital.",
        },
        {
          term: "sandbox",
          meaning: "A virtual test environment (a testnet) that an exchange offers for developers to test on.",
        },
        {
          term: "live",
          meaning: "The real trading environment on an exchange, with real money and financial assets.",
        },
        {
          term: "TWAP",
          meaning: "An execution algorithm that averages over time, splitting the size evenly across regular intervals. In the plugin equitysi/twap.",
        },
        {
          term: "VWAP",
          meaning: "An execution algorithm that follows the curve of the market's historical trading volume. In the plugin equitysi/vwap.",
        },
        {
          term: "best-bid-ask",
          meaning: "An execution strategy that stays at the highest bid or the lowest ask of the order book. In the plugin equitysi/best-bid-ask.",
        },
        {
          term: "join",
          meaning: "Placing a passive order that queues at the current best bid or ask (a Maker).",
        },
        {
          term: "take",
          meaning: "Filling at once by hitting the best price on the other side (a Taker).",
        },
        {
          term: "GTC",
          meaning: "Good 'Til Cancelled: the order stays valid on the order book until it is filled or the person cancels it.",
        },
        {
          term: "IOC",
          meaning: "Immediate Or Cancel: fills at once whatever part can fill, and the rest is cancelled immediately.",
        },
        {
          term: "FOK",
          meaning: "Fill Or Kill: the whole size must fill at once; if it cannot, the whole order is cancelled.",
        },
        {
          term: "kill switch",
          meaning: "A system-level emergency guard that blocks the right to place new orders at once when there is a risk.",
        },
      ],
    },
  ],
};
