import { render } from "@testing-library/react-native";
import type { ReactElement } from "react";
import { I18nProvider } from "../../../i18n";
import { ThemeProvider } from "../../../theme/ThemeProvider";

export type Mode = "light" | "dark";
export const MODES: readonly Mode[] = ["light", "dark"];

/** Renders what a screen would draw: inside the app's theme (light or dark) and its language. */
export function renderIn(element: ReactElement, mode: Mode = "light", locale: "en" | "vi" = "en") {
  return render(
    <ThemeProvider initialMode={mode}>
      <I18nProvider initialLocale={locale}>{element}</I18nProvider>
    </ThemeProvider>,
  );
}

/** The same tree in the same providers, for `rerender`. */
export function wrap(element: ReactElement, mode: Mode = "light", locale: "en" | "vi" = "en") {
  return (
    <ThemeProvider initialMode={mode}>
      <I18nProvider initialLocale={locale}>{element}</I18nProvider>
    </ThemeProvider>
  );
}

export const noop = () => undefined;

/** A promise that the test settles. */
export function pending() {
  let finish = (): void => undefined;
  const promise = new Promise<void>((resolve) => {
    finish = () => resolve();
  });
  return { promise, finish };
}
