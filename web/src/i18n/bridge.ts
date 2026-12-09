import { createElement, useMemo, type ReactNode } from "react";
import { useI18n } from "../lib/i18n";
import { LanguageContext, type LanguageState } from "./context";

// The design's lookup follows the language the person chose in the app: `useI18n().locale` (`vt-locale`), so
// the pages that keep `t(key)` and the screens taken from the design always agree. Mount it inside `I18nProvider`.

export function I18nBridge({ children }: { children?: ReactNode }) {
  const { locale, setLocale } = useI18n();
  const value = useMemo<LanguageState>(() => ({ lang: locale, setLang: setLocale }), [locale, setLocale]);
  return createElement(LanguageContext.Provider, { value }, children);
}
