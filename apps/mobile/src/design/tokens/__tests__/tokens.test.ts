import { createHash } from "node:crypto";
import { colors } from "../../../theme/tokens";
import * as tokens from "../tokens";
import { accents, themes, type ColorTheme, type ThemeName } from "../tokens";

// Contrast is a property of the tokens, so it is tested here once instead of on every screen.

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((at) => Number.parseInt(hex.slice(at, at + 2), 16) / 255);
  const [r = 0, g = 0, b = 0] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return ((light ?? 0) + 0.05) / ((dark ?? 0) + 0.05);
}

function pairs(t: ColorTheme): [string, string, string, number][] {
  return [
    ["text on canvas", t.text.default, t.bg.canvas, 4.5],
    ["text on sidebar", t.text.default, t.bg.sidebar, 4.5],
    ["muted text on sidebar", t.text.muted, t.bg.sidebar, 4.5],
    ["link on raised", t.text.link, t.bg.raised, 4.5],
    ["warning badge on sidebar", t.status.warning, t.bg.sidebar, 4.5],
    ["danger text on sidebar", t.status.danger, t.bg.sidebar, 4.5],
    ["text on surface", t.text.default, t.bg.surface, 4.5],
    ["muted text on the app's page", t.text.muted, t.app.page, 4.5],
    ["muted text on the app's card", t.text.muted, t.app.card, 4.5],
    ["muted text on the app's fill", t.text.muted, t.app.fill, 4.5],
    ["link on the app's page", t.text.link, t.app.page, 4.5],
    ["action text on the add button", t.text.onAction, t.status.infoFill, 4.5],
    ["text on raised", t.text.default, t.bg.raised, 4.5],
    ["text on hover", t.text.default, t.bg.hover, 4.5],
    ["text on highlight", t.text.default, t.bg.highlight, 4.5],
    ["muted text on canvas", t.text.muted, t.bg.canvas, 4.5],
    ["muted text on surface", t.text.muted, t.bg.surface, 4.5],
    ["muted text on raised", t.text.muted, t.bg.raised, 4.5],
    ["muted text on hover", t.text.muted, t.bg.hover, 4.5],
    ["muted text on highlight", t.text.muted, t.bg.highlight, 4.5],
    ["link on surface", t.text.link, t.bg.surface, 4.5],
    ["link on canvas", t.text.link, t.bg.canvas, 4.5],
    ["success text on surface", t.status.success, t.bg.surface, 4.5],
    ["warning text on surface", t.status.warning, t.bg.surface, 4.5],
    ["danger text on surface", t.status.danger, t.bg.surface, 4.5],
    ["success text on canvas", t.status.success, t.bg.canvas, 4.5],
    ["danger text on canvas", t.status.danger, t.bg.canvas, 4.5],
    ["success fill against surface", t.status.successFill, t.bg.surface, 3],
    ["warning fill against surface", t.status.warningFill, t.bg.surface, 3],
    ["danger fill against surface", t.status.dangerFill, t.bg.surface, 3],
    ["info fill against surface", t.status.infoFill, t.bg.surface, 3],
    ["chart series 1 against surface", t.chart.s1, t.bg.surface, 3],
    ["chart series 2 against surface", t.chart.s2, t.bg.surface, 3],
    ["chart series 3 against surface", t.chart.s3, t.bg.surface, 3],
    ["chart series 4 against surface", t.chart.s4, t.bg.surface, 3],
    ["chart series 5 against surface", t.chart.s5, t.bg.surface, 3],
    ["chart series 6 against surface", t.chart.s6, t.bg.surface, 3],
    ["text on danger button", t.text.onAction, t.action.danger, 4.5],
    ["text on pressed danger button", t.text.onAction, t.action.dangerActive, 4.5],
    ["action text on primary", t.text.onAction, t.action.primary, 4.5],
    ["action text on pressed primary", t.text.onAction, t.action.primaryActive, 4.5],
    ["text on secondary", t.text.default, t.action.secondary, 4.5],
    ["success badge", t.status.success, t.status.successBg, 4.5],
    ["warning badge", t.status.warning, t.status.warningBg, 4.5],
    ["danger badge", t.status.danger, t.status.dangerBg, 4.5],
    ["info badge", t.status.info, t.status.infoBg, 4.5],
    ["focus ring on canvas", t.border.focus, t.bg.canvas, 3],
    ["focus ring on surface", t.border.focus, t.bg.surface, 3],
    ["control border on surface", t.border.strong, t.bg.surface, 3],
  ];
}

describe.each(Object.entries(themes))("the %s theme", (_name, theme) => {
  it.each(pairs(theme))("%s reaches the WCAG AA contrast", (_label, foreground, background, minimum) => {
    expect(contrast(foreground, background)).toBeGreaterThanOrEqual(minimum);
  });
});

// The accents of the app: each one, in both themes, is read as text on every surface of the app, carries the text of a
// filled button, and draws a focus ring that is seen.
describe.each(Object.entries(accents))("the %s accent", (_name, accent) => {
  const cases = (Object.keys(themes) as ThemeName[]).flatMap((name): [string, string, string, number][] => {
    const t: ColorTheme = themes[name];
    const { text, fill, tint } = accent[name];
    const surfaces: [string, string][] = [
      ["the page", t.app.page], ["a card", t.app.card], ["a fill", t.app.fill], ["the rail", t.bg.sidebar], ["a raised part", t.bg.raised],
      ["a hovered part", t.bg.hover], ["a marked part", t.bg.highlight], ["its own tint", tint],
      ["the success tint", t.status.successBg], ["the warning tint", t.status.warningBg], ["the danger tint", t.status.dangerBg],
    ];
    return [
      ...surfaces.map(([surface, bg]): [string, string, string, number] => [`${name}: text on ${surface}`, text, bg, 4.5]),
      [`${name}: the words of a filled button`, t.text.onAction, fill, 4.5],
      [`${name}: words on the tint`, t.text.default, tint, 4.5],
      [`${name}: the fill on the page`, fill, t.app.page, 3],
      [`${name}: the fill on a card`, fill, t.app.card, 3],
    ];
  });
  it.each(cases)("%s", (_label, foreground, background, minimum) => {
    expect(contrast(foreground, background)).toBeGreaterThanOrEqual(minimum);
  });
});

// The tokens are the design's, not a copy that may drift: this is the digest of the design's tokens (every exported
// value, in the order of its keys). A token changes in the design first and here by the same step.
const DESIGN_DIGEST = "d7a690185822881da4f0b67ec5dba89bba7277bd7f4c0c37443984648239784a";

function sorted(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map(sorted);
  }
  if (typeof value === "object" && value !== null) {
    return Object.fromEntries(
      Object.entries(value)
        .sort(([a], [b]) => (a < b ? -1 : 1))
        .map(([key, entry]) => [key, sorted(entry)]),
    );
  }
  return value;
}

it("has the values of the design's tokens", () => {
  const values = Object.fromEntries(Object.entries(tokens).filter(([, value]) => typeof value !== "function"));
  expect(createHash("sha256").update(JSON.stringify(sorted(values))).digest("hex")).toBe(DESIGN_DIGEST);
});

describe("the app's colours", () => {
  it.each(["light", "dark"] as const)("are the %s theme's tokens under the names the screens use", (mode) => {
    const theme = themes[mode];
    expect(colors[mode]).toEqual({
      background: theme.app.page,
      surface: theme.app.card,
      surfaceSubtle: theme.app.fill,
      text: theme.text.default,
      textSecondary: theme.text.muted,
      border: theme.app.line,
      primary: theme.action.primary,
      primaryHover: theme.action.primaryActive,
      primaryText: theme.text.onAction,
      success: theme.status.success,
      successBg: theme.status.successBg,
      warning: theme.status.warning,
      warningBg: theme.status.warningBg,
      danger: theme.status.danger,
      dangerBg: theme.status.dangerBg,
      info: theme.status.info,
      infoBg: theme.status.infoBg,
      neutralBadge: theme.text.muted,
      neutralBadgeBg: theme.app.fill,
    });
  });
});
