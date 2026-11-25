import { createContext, Fragment, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { en, type MessageKey, type Messages } from "../locales/en";
import { vi } from "../locales/vi";

export type Locale = "en" | "vi";
export type { MessageKey };
export type Vars = Record<string, string | number>;

export const LOCALES: readonly Locale[] = ["en", "vi"];
export const LOCALE_KEY = "vt-locale";

const DICTIONARIES: Record<Locale, Messages> = { en, vi };

const read = (): Locale => {
  try {
    const v = localStorage.getItem(LOCALE_KEY);
    return v === "vi" || v === "en" ? v : "en";
  } catch {
    return "en";
  }
};

const write = (locale: Locale): void => {
  try {
    localStorage.setItem(LOCALE_KEY, locale);
  } catch {
    /* private window: the choice lasts for this page only */
  }
};

/** Look a key up in a locale, fall back to English and then to the key itself; fill `{name}` placeholders. */
export function translate(locale: Locale, key: MessageKey, vars?: Vars): string {
  const text = DICTIONARIES[locale]?.[key] || en[key] || key;
  if (!vars) return text;
  return text.replace(/\{(\w+)\}/g, (whole, name: string) => (name in vars ? String(vars[name]) : whole));
}

/** Show `code` spans: text between a pair of backticks becomes `<code>`. */
export function rich(text: string): ReactNode {
  return text.split("`").map((part, i) => (i % 2 === 1 ? <code key={i}>{part}</code> : <Fragment key={i}>{part}</Fragment>));
}

export type Translate = (key: MessageKey, vars?: Vars) => string;
export interface I18n {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  t: Translate;
}

// Without a provider (a bare page in a test) everything reads as English.
const Context = createContext<I18n>({
  locale: "en",
  setLocale: () => {},
  t: (key, vars) => translate("en", key, vars),
});

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(read);
  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);
  const value = useMemo<I18n>(
    () => ({
      locale,
      setLocale: (next) => {
        setLocaleState(next);
        write(next);
      },
      t: (key, vars) => translate(locale, key, vars),
    }),
    [locale],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useI18n(): I18n {
  return useContext(Context);
}
