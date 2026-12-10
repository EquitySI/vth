import { themes, type ColorTheme } from "../design/tokens/tokens";

// The app's colours are the design's: the names the screens already use, each one a value of the design's tokens.
function fromDesign(theme: ColorTheme) {
  return {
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
  };
}

export const colors = {
  light: fromDesign(themes.light),
  dark: fromDesign(themes.dark),
};

export const spacing = {
  xs: 4,
  sm: 8,
  md: 16,
  lg: 24,
  xl: 32,
};

export const minTouchTarget = 44;

export const typography = {
  title: { fontSize: 24, fontWeight: "700" as const },
  heading: { fontSize: 18, fontWeight: "600" as const },
  body: { fontSize: 15, fontWeight: "400" as const },
  caption: { fontSize: 13, fontWeight: "400" as const },
  code: { fontSize: 14, fontFamily: "monospace" },
};
