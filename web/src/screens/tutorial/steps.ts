import type { TutorialStep } from "../../design/contract/tutorial";

// The content of the Tutorial (Spec 16 section 18.30): static text shipped with the web build, so it needs no
// command and has no loading, empty or error state. Each step names the real screen that does it, and the same
// step as a command for someone who prefers a terminal. The alpha is one the Generate
// examples action makes (Spec 18 section 8), so a person with nothing can still follow along.

export const STEPS: readonly TutorialStep[] = [
  {
    id: "download",
    title: "Download data",
    summary: "A backtest runs on a dataset, so the first step is to get market data onto this PC.",
    how: [
      "Open Download data.",
      "Choose a broker, a market type and a bar size (1m or 1d). The symbols come from that market's list.",
      "Press Check, then Start.",
      "Watch the job under Jobs in the top bar until it ends.",
    ],
    result: "The dataset shows in Datasets with the symbols it holds and its dates.",
    command: "vth data download -s binance -m spot --interval 1d",
    address: "/research/datasets/download",
    open: "Open Download data",
    help: { label: "Or generate the examples", address: "/examples" },
  },
  {
    id: "alpha",
    title: "Write an alpha",
    summary: "An alpha is the rule that says what to hold. Write one in Alpha Studio or start from a demo.",
    how: [
      "Open Alpha Studio and choose New alpha.",
      "Give it a name and choose its data: bar size, markets and symbols.",
      "Write or paste the rule in the editor.",
      "Press Validate. Fix what it marks until it says Valid.",
      "Save it.",
    ],
    result: "The alpha is in the Alpha library, marked Valid.",
    command: "vth alphas new my_momentum",
    address: "/research/alphas/new",
    open: "Open Alpha Studio",
    help: { label: "Or start from a demo alpha", address: "/research/alphas" },
  },
  {
    id: "backtest",
    title: "Run a backtest",
    summary: "A backtest replays the alpha on its data and measures what it would have earned.",
    how: [
      "Open Runs and choose New backtest.",
      "Pick the alpha and a market profile. The data is the alpha's.",
      "Press Run. It starts a job; the result opens when it ends.",
    ],
    result: "A run with its return, its drawdown and its curve, listed in Runs.",
    command: "vth backtest -a my_momentum -p binance_perp",
    address: "/research/runs",
    open: "Open Runs",
    help: null,
  },
  {
    id: "compare",
    title: "Compare runs",
    summary: "One run proves little. Put two side by side to see whether a change helped.",
    how: [
      "Open Runs and tick two or more runs.",
      "Press Compare.",
      "Read the metrics and the curves side by side. The assumptions are listed too.",
    ],
    result: "A comparison of the runs: the better value of each metric is marked.",
    command: "vth runs compare RUN_A RUN_B",
    address: "/research/runs",
    open: "Open Runs",
    help: null,
  },
  {
    id: "paper",
    title: "Try paper trading",
    summary: "Paper trading runs the alpha on live prices with test money, before it ever touches a real account.",
    how: [
      "Open Paper.",
      "Start a session from the alpha you compared, or run the command below at the PC.",
      "Check back later: orders, fills and the drift from the backtest appear there.",
    ],
    result: "A paper session with its positions, its fills and its drift.",
    command: "vth paper start -a my_momentum",
    address: "/paper",
    open: "Open Paper",
    help: null,
  },
];
