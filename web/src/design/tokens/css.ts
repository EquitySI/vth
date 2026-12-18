import {
  app,
  appFontSize,
  borderWidth,
  breakpoint,
  duration,
  elevation,
  fontFamily,
  fontSize,
  fontWeight,
  layout,
  lineHeight,
  radius,
  space,
  target,
  themes,
  zIndex,
  type ColorTheme,
} from "./tokens";

// tokens.ts as CSS custom properties: --space-3, --font-size-md, --color-text-muted, ...
// The app shell puts this text in a <style> element once; the CSS of the primitives reads it.
//
// Themes: the first theme is :root. [data-theme="<name>"] picks another on purpose; with no
// data-theme the system decides ("Auto", the default): dark when the system asks for it.

type Values = Readonly<Record<string | number, string | number>>;

function kebab(name: string | number): string {
  return String(name).replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);
}

function declarations(prefix: string, values: Values, unit = ""): string[] {
  return Object.entries(values).map(([name, value]) => {
    const text = typeof value === "number" && unit ? `${value}${unit}` : String(value);
    return `  --${prefix}-${kebab(name)}: ${text};`;
  });
}

function colors(theme: ColorTheme): string[] {
  return Object.entries(theme).flatMap(([group, values]) => declarations(`color-${group}`, values));
}

export function tokensCss(): string {
  const base = [
    ...declarations("space", space, "px"),
    ...declarations("radius", radius, "px"),
    ...declarations("border-width", borderWidth, "px"),
    ...declarations("font-size", fontSize, "px"),
    ...declarations("font-weight", fontWeight),
    ...declarations("line-height", lineHeight),
    ...declarations("font-family", fontFamily),
    ...declarations("duration", duration, "ms"),
    ...declarations("target", target, "px"),
    ...declarations("breakpoint", breakpoint, "px"),
    ...declarations("layout", layout, "px"),
    ...declarations("elevation", elevation),
    ...declarations("z", zIndex),
    // The one focus ring: a 2 px line in the focus color. `offset` stands it off the control; `inset` draws it inside the
    // edge, for a control that touches its neighbours or sits in a scrolling box that would cut it off.
    `  --focus-ring: var(--border-width-focus) solid var(--color-border-focus);`,
    `  --focus-offset: var(--border-width-focus);`,
    `  --focus-inset: calc(-1 * var(--border-width-focus));`,
    ...declarations("app", app, "px"),
  ];
  const [first, ...others] = Object.entries(themes);
  const blocks = [
    `:root {\n  color-scheme: light dark;\n${[...base, ...(first ? colors(first[1]) : [])].join("\n")}\n}`,
  ];
  for (const [name, theme] of others) {
    blocks.push(`:root[data-theme="${name}"] {\n  color-scheme: ${name};\n${colors(theme).join("\n")}\n}`);
    blocks.push(
      `@media (prefers-color-scheme: ${name}) {\n  :root:not([data-theme="${first?.[0] ?? "light"}"]):not([data-theme="${name}"]) {\n${colors(theme).join("\n")}\n  }\n}`,
    );
  }
  if (first) {
    blocks.push(`:root[data-theme="${first[0]}"] {\n  color-scheme: ${first[0]};\n}`);
  }
  // The app's type is one step larger than the workspace's.
  blocks.push(`[data-platform="app"] {\n${declarations("font-size", appFontSize, "px").join("\n")}\n  font-size: var(--font-size-md);\n}`);
  return `${blocks.join("\n")}\n`;
}
