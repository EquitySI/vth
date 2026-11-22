export const colors = {
  light: {
    background: "#f8fafc",
    surface: "#ffffff",
    surfaceSubtle: "#f1f5f9",
    text: "#0f172a",
    textSecondary: "#64748b",
    border: "#e2e8f0",
    primary: "#2563eb",
    primaryHover: "#1d4ed8",
    primaryText: "#ffffff",
    success: "#16a34a",
    successBg: "#dcfce7",
    warning: "#d97706",
    warningBg: "#fef3c7",
    danger: "#dc2626",
    dangerBg: "#fee2e2",
    info: "#0284c7",
    infoBg: "#e0f2fe",
    neutralBadge: "#64748b",
    neutralBadgeBg: "#f1f5f9",
  },
  dark: {
    background: "#090d16",
    surface: "#131b2e",
    surfaceSubtle: "#1e293b",
    text: "#f8fafc",
    textSecondary: "#94a3b8",
    border: "#334155",
    primary: "#3b82f6",
    primaryHover: "#60a5fa",
    primaryText: "#ffffff",
    success: "#22c55e",
    successBg: "#052e16",
    warning: "#f59e0b",
    warningBg: "#451a03",
    danger: "#ef4444",
    dangerBg: "#450a0a",
    info: "#38bdf8",
    infoBg: "#082f49",
    neutralBadge: "#94a3b8",
    neutralBadgeBg: "#1e293b",
  },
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
