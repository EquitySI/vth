// The design tokens: the only file where a raw color, size, font or time is written. Base scales
// first, then the two themes: what each color is for. The web reads them as CSS custom properties
// (css.ts); React Native imports this file as it is (a number is px on the web and dp on a phone).
//
// The theme values are the token table of Spec 16 section 16 (one table for every platform). Where a
// value fails the 4.5:1 text contrast on its tint, the role keeps the Spec value as a *fill* (a dot,
// a line, a bar) and adds a darker or lighter *text* value; both are named below.

// The look is dense and neutral: small type, 28 px controls, 30 px rows, little padding, gray surfaces with
// hairline borders, one blue for links and focus, and a near-white (dark) or near-black (light) primary button.
export const space = { 0: 0, half: 2, 1: 4, 2: 6, 3: 8, 4: 12, 5: 16, 6: 24, 7: 32, 8: 48 } as const;
export const radius = { sm: 4, md: 6, lg: 8, xl: 12, pill: 999 } as const;
export const borderWidth = { thin: 1, focus: 2 } as const;
export const fontSize = { xs: 11, sm: 12, md: 13, lg: 14, xl: 16, xxl: 22 } as const;
// The app (tablet and phone) is read at arm's length and tapped: one step larger.
export const appFontSize = { xs: 12, sm: 13, md: 14, lg: 15, xl: 17, xxl: 24 } as const;
export const fontWeight = { regular: 400, medium: 500, bold: 600 } as const;
export const lineHeight = { tight: 1.25, normal: 1.45 } as const;
export const fontFamily = {
  // "Inter Variable" is bundled with the app (@fontsource-variable/inter): no font is loaded from elsewhere.
  sans: '"Inter Variable", system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif',
  mono: 'ui-monospace, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace',
} as const;
export const duration = { fast: 120, normal: 200, slow: 320 } as const;
// The smallest control: 24 everywhere (WCAG 2.5.8), 44 on a touch screen. `control` is the height
// of a dense desktop control, `row` of a table row or a sidebar row.
export const target = { min: 24, touch: 44, control: 28, row: 30 } as const;
// CSS cannot read a variable in @media or @container: the CSS writes these same numbers.
//   phone      the app: below this a bottom tab bar, from it a side rail with list and detail
//   window     the workspace: below this the sidebar is hidden until asked, the dock is a sheet
//   desktop    the width where the web and the desktop app show the workspace (the design widths)
//   touch      a touch screen (`pointer: coarse` and `hover: none`) draws the app up to here: a tablet in landscape is still
//              the app, a mouse window of the same width is the PC. The CSS writes it as
//              `@media (max-width: 1023px), (max-width: 1366px) and (pointer: coarse) and (hover: none)`
//   tabletWide a width class: a tablet in landscape, and what the PC frame hands to its screens
//   twoPane    the workspace: from here the dock sits beside the page
export const breakpoint = { phone: 700, window: 900, desktop: 1024, tabletWide: 1100, twoPane: 1280, touch: 1366 } as const;
export const layout = {
  content: 1600,
  chat: 760,
  sidebarMin: 208,
  sidebarDefault: 256,
  sidebarMax: 400,
  topBar: 40,
  menu: 240,
  railWide: 256,
  railSlim: 48,
  appRail: 80,
  appList: 360, // the app: a list beside its detail is at least this wide, or half the room
  tabStrip: 36,
  statusBar: 24,
  tabBar: 56,
  appBar: 44,
  // The chat panel of the PC (Agent Dock): 560 by default, 360 to 960 by its left edge. The page beside it keeps
  // `dockPageMin`; a window below 900 px draws the dock as a sheet.
  dockMin: 360,
  dockDefault: 560,
  dockMax: 960,
  dockStep: 16,
  dockStepBig: 64,
  dockPageMin: 640,
  // Narrow side parts of a page: a column beside a list, and the width of a popover.
  paneMin: 320,
  popoverWidth: 380,
  panelDefault: 220,
  sheet: 560,
  dialog: 520,
  // A form on a wide page of the PC: its fields stop here, on the page's left edge, so a short value is not a field
  // across the page.
  form: 640,
} as const;
// The phone and tablet look (below the desktop width): what a large title, a grouped list, a sheet and the floating
// controls measure. `dockBottom` is where the floating search bar and add button stop: the shell sets it to the
// height of a phone's tab bar.
export const app = {
  title: 28,
  context: 14,
  section: 15,
  rowTitle: 16,
  sheetTitle: 17,
  tabLabel: 11,
  tabIcon: 24,
  cardRadius: 20,
  sheetRadius: 26,
  round: 40,
  fab: 56,
  search: 48,
  field: 16,
  lead: 40,
  dot: 8,
  grabWidth: 36,
  grabHeight: 5,
  dockBottom: 0,
  // A row of a grouped list: its least height and the room above and under its text (the density changes both).
  rowMin: 52,
  rowPad: 8,
} as const;
// What a person changes on their own phone or tablet (contract/appPrefs.ts). The PC reads none of it: css.ts writes these
// under attributes only the app's shell sets.
// The text size multiplies every text of the app; a field stays at 16 px or more (below it iOS zooms in) and a tab's label
// stops where five still fit a phone.
export const appTextScale = { small: 0.92, standard: 1, large: 1.15, largest: 1.3 } as const;
export const appFieldMin = 16;
export const appTabLabelMax = 13;
/** How close the rows of a list are. A row is never under the touch target. */
export const appDensity = {
  compact: { rowMin: target.touch, rowPad: 4 },
  standard: { rowMin: app.rowMin, rowPad: app.rowPad },
  roomy: { rowMin: 64, rowPad: 14 },
} as const;
// The stacking order, lowest first; the only place a layer number is written (CSS reads --z-*). The numbers are the
// ones the design has always used, now with names. The first four order things inside a view (a sticky header over
// its cells, a column pinned over the rows, a corner over both, a sticky action bar); `tabs` is the phone's tab bar;
// then the layers that cover the page, each above the one before: a toast, the dock sheet below 900 px, the sidebar
// opened over the page (its scrim is one below), a dialog, a menu or popover (its scrim; the popup is one above),
// and the hint of a control on top of everything.
export const zIndex = {
  sticky: 1,
  raised: 2,
  overlap: 3,
  bar: 5,
  floating: 8,
  tabs: 10,
  toast: 30,
  dock: 35,
  sidebar: 40,
  dialog: 50,
  popover: 60,
  tooltip: 70,
} as const;
export const elevation = {
  popover: "0 8px 24px rgba(0, 0, 0, 0.28), 0 1px 3px rgba(0, 0, 0, 0.2)",
  dialog: "0 16px 48px rgba(0, 0, 0, 0.36)",
  sheet: "0 -8px 32px rgba(0, 0, 0, 0.3)",
  scrim: "rgba(0, 0, 0, 0.56)",
} as const;

const palette = {
  white: "#ffffff",
  // dark theme: neutral grays
  d_bg: "#161616",
  d_sidebar: "#202020",
  d_panel: "#1b1b1b",
  d_panel2: "#242424",
  d_hover: "#2b2b2b",
  d_selected: "#323232",
  d_border: "#2e2e2e",
  d_borderStrong: "#6e6e6e",
  d_text: "#ececec",
  d_muted: "#a3a3a3",
  d_faint: "#707070",
  d_link: "#7cacf8",
  d_primary: "#ececec",
  d_primaryActive: "#cfcfcf",
  d_good: "#4ac786",
  d_goodTint: "#17271e",
  d_bad: "#f4787a",
  d_badActive: "#ff9a9c",
  d_badTint: "#2f1b1c",
  d_warn: "#e5b454",
  d_warnTint: "#2b2415",
  d_infoTint: "#182335",
  d_ink: "#161616",
  // the app's surfaces: a page behind its cards
  d_appPage: "#0b0b0c",
  d_appCard: "#1c1c1e",
  d_appFill: "#2c2c2e",
  d_appLine: "#343437",
  l_appPage: "#f2f2f5",
  l_appCard: "#ffffff",
  l_appFill: "#e8e8ec",
  l_appLine: "#e3e3e7",
  // light theme
  l_bg: "#ffffff",
  l_sidebar: "#f5f5f5",
  l_panel: "#ffffff",
  l_panel2: "#f6f6f6",
  l_hover: "#eeeeee",
  l_selected: "#e7e7e7",
  l_border: "#e4e4e4",
  l_borderStrong: "#878787",
  l_text: "#1a1a1a",
  l_muted: "#595959",
  l_faint: "#8a8a8a",
  l_link: "#1b57c0",
  l_focus: "#2563eb",
  l_primary: "#1f1f1f",
  l_primaryActive: "#3d3d3d",
  l_good: "#0e9a58",
  l_goodText: "#0a7440",
  l_goodTint: "#e5f5ec",
  l_bad: "#d63c3f",
  l_badText: "#b22427",
  l_badActive: "#8f1b1e",
  l_badTint: "#fcebeb",
  l_warn: "#b9780b",
  l_warnText: "#855300",
  l_warnTint: "#fbf1dc",
  l_infoTint: "#e8effc",
  // categorical chart series, validated against both panels
  d_s1: "#6b9bff",
  d_s2: "#e9b350",
  d_s3: "#34c47c",
  d_s4: "#c58bff",
  d_s5: "#ff8f6b",
  d_s6: "#4fd0e0",
  l_s1: "#2e62d8",
  l_s2: "#b9780b",
  l_s3: "#0e9a58",
  l_s4: "#8a43d6",
  l_s5: "#cc4f22",
  l_s6: "#0b7f92",
  // the nine harness marks: one hue each, a fill the badge tints over the surface (the initials stay in the text color)
  d_h_agy: "#6b9bff",
  d_h_claude: "#ff8f6b",
  d_h_codex: "#34c47c",
  d_h_devin: "#4fd0e0",
  d_h_grok: "#b4bcc8",
  d_h_omp: "#c58bff",
  d_h_opencode: "#e9b350",
  d_h_pi: "#f58cbf",
  d_h_qwen: "#b5d84b",
  l_h_agy: "#2e62d8",
  l_h_claude: "#cc4f22",
  l_h_codex: "#0e9a58",
  l_h_devin: "#0b7f92",
  l_h_grok: "#5b6470",
  l_h_omp: "#8a43d6",
  l_h_opencode: "#b9780b",
  l_h_pi: "#c0357a",
  l_h_qwen: "#68880e",
  // the accents of the app beside the default blue (text, fill, tint). None is a green, an amber or a red: those are states.
  d_violet: "#b9a0ff",
  d_violetTint: "#231c35",
  d_teal: "#5fc9d6",
  d_tealTint: "#14282b",
  d_pink: "#f29ac4",
  d_pinkTint: "#301c27",
  d_graphite: "#bac1cd",
  d_graphiteTint: "#24262b",
  l_violet: "#6431bd",
  l_violetFill: "#7a45d8",
  l_violetTint: "#f0eafd",
  l_teal: "#0a5c68",
  l_tealFill: "#0b7f92",
  l_tealTint: "#e2f3f5",
  l_pink: "#9c2160",
  l_pinkFill: "#c0357a",
  l_pinkTint: "#fcebf3",
  l_graphite: "#404652",
  l_graphiteFill: "#5b6470",
  l_graphiteTint: "#eceef1",
} as const;

export interface ColorTheme {
  bg: { canvas: string; sidebar: string; surface: string; raised: string; hover: string; highlight: string };
  text: { default: string; muted: string; faint: string; onAction: string; link: string };
  border: { default: string; strong: string; focus: string };
  action: {
    primary: string;
    primaryActive: string;
    secondary: string;
    secondaryActive: string;
    danger: string;
    dangerActive: string;
  };
  status: {
    success: string;
    successFill: string;
    successBg: string;
    warning: string;
    warningFill: string;
    warningBg: string;
    danger: string;
    dangerFill: string;
    dangerBg: string;
    info: string;
    infoFill: string;
    infoBg: string;
  };
  chart: { s1: string; s2: string; s3: string; s4: string; s5: string; s6: string; grid: string };
  /** The hue of each harness's badge (HarnessBadge): a rounded square with the initials on a tint of it. */
  harness: { agy: string; claude: string; codex: string; devin: string; grok: string; omp: string; opencode: string; pi: string; qwen: string };
  /** The phone and tablet: the page, the cards on it, the soft fill of round buttons and fields, the hairlines. */
  app: { page: string; card: string; fill: string; line: string };
}

// The first theme is the default for the :root rules; "auto" follows the system (css.ts).
export const themes = {
  light: {
    bg: {
      canvas: palette.l_bg,
      sidebar: palette.l_sidebar,
      surface: palette.l_panel,
      raised: palette.l_panel2,
      hover: palette.l_hover,
      highlight: palette.l_selected,
    },
    text: {
      default: palette.l_text,
      muted: palette.l_muted,
      faint: palette.l_faint,
      onAction: palette.white,
      link: palette.l_link,
    },
    border: { default: palette.l_border, strong: palette.l_borderStrong, focus: palette.l_focus },
    action: {
      primary: palette.l_primary,
      primaryActive: palette.l_primaryActive,
      secondary: palette.l_panel2,
      secondaryActive: palette.l_hover,
      danger: palette.l_badText,
      dangerActive: palette.l_badActive,
    },
    status: {
      success: palette.l_goodText,
      successFill: palette.l_good,
      successBg: palette.l_goodTint,
      warning: palette.l_warnText,
      warningFill: palette.l_warn,
      warningBg: palette.l_warnTint,
      danger: palette.l_badText,
      dangerFill: palette.l_bad,
      dangerBg: palette.l_badTint,
      info: palette.l_link,
      infoFill: palette.l_focus,
      infoBg: palette.l_infoTint,
    },
    chart: {
      s1: palette.l_s1,
      s2: palette.l_s2,
      s3: palette.l_s3,
      s4: palette.l_s4,
      s5: palette.l_s5,
      s6: palette.l_s6,
      grid: palette.l_border,
    },
    harness: {
      agy: palette.l_h_agy,
      claude: palette.l_h_claude,
      codex: palette.l_h_codex,
      devin: palette.l_h_devin,
      grok: palette.l_h_grok,
      omp: palette.l_h_omp,
      opencode: palette.l_h_opencode,
      pi: palette.l_h_pi,
      qwen: palette.l_h_qwen,
    },
    app: { page: palette.l_appPage, card: palette.l_appCard, fill: palette.l_appFill, line: palette.l_appLine },
  },
  dark: {
    bg: {
      canvas: palette.d_bg,
      sidebar: palette.d_sidebar,
      surface: palette.d_panel,
      raised: palette.d_panel2,
      hover: palette.d_hover,
      highlight: palette.d_selected,
    },
    text: {
      default: palette.d_text,
      muted: palette.d_muted,
      faint: palette.d_faint,
      onAction: palette.d_ink,
      link: palette.d_link,
    },
    border: { default: palette.d_border, strong: palette.d_borderStrong, focus: palette.d_link },
    action: {
      primary: palette.d_primary,
      primaryActive: palette.d_primaryActive,
      secondary: palette.d_panel2,
      secondaryActive: palette.d_hover,
      danger: palette.d_bad,
      dangerActive: palette.d_badActive,
    },
    status: {
      success: palette.d_good,
      successFill: palette.d_good,
      successBg: palette.d_goodTint,
      warning: palette.d_warn,
      warningFill: palette.d_warn,
      warningBg: palette.d_warnTint,
      danger: palette.d_bad,
      dangerFill: palette.d_bad,
      dangerBg: palette.d_badTint,
      info: palette.d_link,
      infoFill: palette.d_link,
      infoBg: palette.d_infoTint,
    },
    chart: {
      s1: palette.d_s1,
      s2: palette.d_s2,
      s3: palette.d_s3,
      s4: palette.d_s4,
      s5: palette.d_s5,
      s6: palette.d_s6,
      grid: palette.d_border,
    },
    harness: {
      agy: palette.d_h_agy,
      claude: palette.d_h_claude,
      codex: palette.d_h_codex,
      devin: palette.d_h_devin,
      grok: palette.d_h_grok,
      omp: palette.d_h_omp,
      opencode: palette.d_h_opencode,
      pi: palette.d_h_pi,
      qwen: palette.d_h_qwen,
    },
    app: { page: palette.d_appPage, card: palette.d_appCard, fill: palette.d_appFill, line: palette.d_appLine },
  },
} satisfies Record<string, ColorTheme>;

export type ThemeName = keyof typeof themes;

/** One accent in one theme: links and marks as text, the filled parts (the add button, a chosen dot), the tint behind. */
export interface AccentColors {
  text: string;
  fill: string;
  tint: string;
}
// The accent a person picks for the app: it takes the place of the blue of links, focus and marks. Every pair is
// contrast-checked in both themes (tokens.test.ts).
export const accents = {
  blue: {
    light: { text: palette.l_link, fill: palette.l_focus, tint: palette.l_infoTint },
    dark: { text: palette.d_link, fill: palette.d_link, tint: palette.d_infoTint },
  },
  violet: {
    light: { text: palette.l_violet, fill: palette.l_violetFill, tint: palette.l_violetTint },
    dark: { text: palette.d_violet, fill: palette.d_violet, tint: palette.d_violetTint },
  },
  teal: {
    light: { text: palette.l_teal, fill: palette.l_tealFill, tint: palette.l_tealTint },
    dark: { text: palette.d_teal, fill: palette.d_teal, tint: palette.d_tealTint },
  },
  pink: {
    light: { text: palette.l_pink, fill: palette.l_pinkFill, tint: palette.l_pinkTint },
    dark: { text: palette.d_pink, fill: palette.d_pink, tint: palette.d_pinkTint },
  },
  graphite: {
    light: { text: palette.l_graphite, fill: palette.l_graphiteFill, tint: palette.l_graphiteTint },
    dark: { text: palette.d_graphite, fill: palette.d_graphite, tint: palette.d_graphiteTint },
  },
} as const satisfies Record<string, Record<ThemeName, AccentColors>>;
