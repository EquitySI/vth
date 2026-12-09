import type { ThemeChoice } from "./systemMenu";

/** The theme the palette's "Change theme" moves to: Auto, Light, Dark, and round again. */
export function nextTheme(theme: ThemeChoice): ThemeChoice {
  return theme === "auto" ? "light" : theme === "light" ? "dark" : "auto";
}
