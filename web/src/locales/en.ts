/**
 * English UI strings (the default locale and the source of truth for every key).
 * `vi.ts` is typed against `typeof en`, so a missing or extra key is a compile error.
 * Placeholders look like `{name}` and are filled by `t(key, { name })`.
 * A pair of backticks marks inline code (see `rich` in `lib/i18n.tsx`).
 */
export const en = {
  // common
  "common.browse": "Browse…",
  "common.copy": "Copy",
  "common.copied": "Copied",

  // sidebar and page titles
  "nav.overview": "Overview",
  "nav.alphas": "Alphas",
  "nav.optimize": "Optimize",
  "nav.runs": "Runs",
  "nav.paper": "Paper",
  "nav.connectors": "Connectors",
  "nav.ohlcv": "OHLCV store",
  "nav.datasets": "Datasets",
  "nav.profiles": "Profiles",
  "nav.bots": "Bots",
  "nav.chat": "Agent Chat",
  "nav.tutorial": "Tutorial",
  "nav.expand": "Expand the menu",
  "nav.collapse": "Collapse the menu",

  // top bar
  "topbar.pbtAnswers": "pbt answers",
  "topbar.offline": "offline",
  "topbar.liveTitle": "Realtime feeds running",
  "topbar.live": "● live {n}",
  "topbar.jobsTitle": "Downloads, backtests and other jobs running",
  "topbar.jobs": "jobs {n}",
  "topbar.theme": "Theme",
  "topbar.themeAuto": "Auto (follow the system)",
  "topbar.themeLight": "Light",
  "topbar.themeDark": "Dark",
  "topbar.language": "Language",
  "topbar.refreshTitle": "Refresh every list",
  "topbar.refresh": "Refresh",

  // overview
  "overview.title": "Overview",
  "overview.sub": "Research on the data you hold: alphas, their backtests and the bars behind them.",
  "overview.statAlphas": "Alphas",
  "overview.statWithBacktest": "With a backtest",
  "overview.statRuns": "Runs",
  "overview.statDatasets": "Datasets",
  "overview.statBars": "OHLCV bars",
  "overview.statLiveFeeds": "Live feeds",
  "overview.bestBySharpe": "Best by Sharpe",
  "overview.allAlphas": "All alphas →",
  "overview.colAlpha": "Alpha",
  "overview.colSharpe": "Sharpe",
  "overview.colReturn": "Return",
  "overview.colMaxDd": "Max DD",
  "overview.noBacktests": "No backtests yet. Open an alpha and run one.",
  "overview.recentRuns": "Recent runs",
  "overview.allRuns": "All runs →",
  "overview.colRun": "Run",
  "overview.colDataset": "Dataset",
  "overview.colState": "State",
  "overview.colWhen": "When",
  "overview.marketData": "Market data",
  "overview.ohlcvStore": "OHLCV store →",
  "overview.instrumentsBars": "instruments · {rows} bars",
  "overview.storeEmpty": "The store is empty.",
  "overview.downloadData": "Download data",

  // setup
  "setup.title": "Setup",
  "setup.sub": "The app runs the pbt command line program for every action.",
  "setup.notFound": "pbt was not found. Install it with `pip install vector-trading` (or build the wheel with `maturin build`), then pick the `pbt` file below, or leave the path empty to search the PATH.",
  "setup.pbtPath": "Path of pbt",
  "setup.pbtPlaceholder": "search PATH",
  "setup.dataDir": "Data directory (alphas, datasets, runs)",
  "setup.save": "Save and check",
  "setup.using": "Using {path}.",
  "setup.usingVersion": "Using {path} (version {version}).",
  "setup.notFoundAtPath": "pbt was not found at that path.",

  // tutorial chrome (the lessons themselves live in content/tutorial)
  "tutorial.title": "Tutorial",
  "tutorial.sub": "From the platform and quant basics to bots and automation. Original English terms are kept as is.",
  "tutorial.tabLessons": "Lessons",
  "tutorial.tabGlossary": "Quant Glossary",
  "tutorial.searchLabel": "Search tutorial",
  "tutorial.searchLessons": "Search lessons, key terms and content…",
  "tutorial.searchGlossary": "Search glossary terms…",
  "tutorial.levelLabel": "Level",
  "tutorial.allLevels": "All levels",
  "tutorial.topicLabel": "Topic",
  "tutorial.allTopics": "All topics",
  "tutorial.countLessons": "{shown}/{total} lessons",
  "tutorial.countTerms": "{shown}/{total} terms",
  "tutorial.outline": "Lesson outline",
  "tutorial.noLesson": "No lesson matches these filters.",
  "tutorial.pickDifferent": "Pick a different level, topic or search to see lessons.",
  "tutorial.noTerm": "No glossary term matches these filters.",
  "tutorial.readMinutes": "{n} min read",
  "tutorial.keyTerms": "Key terms",
  "tutorial.lessonNav": "Lesson navigation",
  "tutorial.previous": "Previous",
  "tutorial.next": "Next",
  "tutorial.copyCode": "Copy code",
  "tutorial.calloutInfo": "Info",
  "tutorial.calloutTip": "Tip",
  "tutorial.calloutWarning": "Warning",
} as const satisfies Record<string, string>;

/** The exact shape of a dictionary: `vi` must have the same keys. */
export type Messages = { [K in keyof typeof en]: string };
export type MessageKey = keyof Messages;
