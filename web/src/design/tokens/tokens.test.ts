import { tokensCss } from "./css";
import { themes, type ColorTheme } from "./tokens";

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

it("every var() in the CSS names a token", () => {
  const defined = new Set([...tokensCss().matchAll(/--([a-z0-9-]+):/g)].map((match) => match[1]));
  const sheets = import.meta.glob<string>("../**/*.css", { query: "?raw", import: "default", eager: true });
  const missing = Object.entries(sheets).flatMap(([file, text]) =>
    [...text.matchAll(/var\(--([a-z0-9-]+)/g)]
      .map((match) => match[1])
      .filter((name) => name !== undefined && !defined.has(name))
      .map((name) => `${file}: --${name}`),
  );
  expect(missing).toEqual([]);
});

// A layer number is written once, in tokens.ts (zIndex); the CSS reads var(--z-*).
it("every z-index in the CSS reads the --z-* scale", () => {
  const sheets = import.meta.glob<string>("../**/*.css", { query: "?raw", import: "default", eager: true });
  const literal = Object.entries(sheets).flatMap(([file, text]) =>
    [...text.matchAll(/z-index:\s*(-?\d+)\s*;/g)]
      .map((match) => `${file}: z-index: ${match[1]}`),
  );
  expect(literal).toEqual([]);
});

// Every text role on every surface it can sit on, not only the pairs listed above. `faint` is a fill and an icon
// colour (a handle, a dot, a disabled label): it is never text, so it is not in this list.
describe.each(Object.entries(themes))("the %s theme: text on every surface", (_name, t) => {
  const texts: [string, string][] = [
    ["text", t.text.default],
    ["muted text", t.text.muted],
    ["link", t.text.link],
    ["success text", t.status.success],
    ["warning text", t.status.warning],
    ["danger text", t.status.danger],
    ["info text", t.status.info],
  ];
  const surfaces: [string, string][] = [
    ["canvas", t.bg.canvas],
    ["sidebar", t.bg.sidebar],
    ["surface", t.bg.surface],
    ["raised", t.bg.raised],
    ["hover", t.bg.hover],
    ["highlight", t.bg.highlight],
    ["app page", t.app.page],
    ["app card", t.app.card],
    ["app fill", t.app.fill],
    ["success tint", t.status.successBg],
    ["warning tint", t.status.warningBg],
    ["danger tint", t.status.dangerBg],
    ["info tint", t.status.infoBg],
  ];
  const cases = texts.flatMap(([text, fg]) => surfaces.map(([surface, bg]): [string, string, string] => [`${text} on ${surface}`, fg, bg]));
  it.each(cases)("%s reaches 4.5:1", (_label, fg, bg) => {
    expect(contrast(fg, bg)).toBeGreaterThanOrEqual(4.5);
  });
});

// The harness badge: the initials (text color) sit on 20 percent of the harness hue over the surface, and the badge is
// drawn on a surface, a raised row or a hovered row. color-mix in sRGB is a straight mix of the channels.
function mix(hue: string, over: string, share: number): string {
  const part = (at: number) => Math.round(Number.parseInt(hue.slice(at, at + 2), 16) * share + Number.parseInt(over.slice(at, at + 2), 16) * (1 - share));
  return `#${[1, 3, 5].map((at) => part(at).toString(16).padStart(2, "0")).join("")}`;
}

describe.each(Object.entries(themes))("the %s theme: harness badges", (_name, t) => {
  const cases = Object.entries(t.harness).flatMap(([harness, hue]) =>
    [
      ["surface", t.bg.surface],
      ["raised", t.bg.raised],
      ["hover", t.bg.hover],
      ["highlight", t.bg.highlight],
    ].map((surface): [string, string, string] => [`${harness} on ${surface[0]}`, hue, surface[1] ?? ""]),
  );
  it.each(cases)("%s: the initials reach 4.5:1 on the tint", (_label, hue, surface) => {
    expect(contrast(t.text.default, mix(hue, surface, 0.2))).toBeGreaterThanOrEqual(4.5);
  });
  it("each harness has its own hue", () => {
    expect(new Set(Object.values(t.harness)).size).toBe(9);
  });
});
