import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { en } from "./en";
import { vi } from "./vi";
import {
  DEFAULT_LOCALE,
  LOCALE_STORAGE_KEY,
  type I18nContextValue,
  type Locale,
  type Translations,
} from "./types";

const DICTIONARIES: Record<Locale, Translations> = { en, vi };

export function isValidLocale(value: unknown): value is Locale {
  return value === "en" || value === "vi";
}

// Safe default "en" context so isolated component tests render without requiring I18nProvider.
const defaultContext: I18nContextValue = {
  locale: DEFAULT_LOCALE,
  setLocale: () => {},
  t: en,
};

const I18nContext = createContext<I18nContextValue>(defaultContext);

export function I18nProvider({
  children,
  initialLocale = DEFAULT_LOCALE,
}: {
  children: React.ReactNode;
  initialLocale?: Locale;
}) {
  const [locale, setLocaleState] = useState<Locale>(initialLocale);

  useEffect(() => {
    let mounted = true;
    AsyncStorage.getItem(LOCALE_STORAGE_KEY)
      .then((saved) => {
        if (!mounted || !saved) return;
        if (isValidLocale(saved) && saved !== initialLocale) {
          setLocaleState(saved);
        }
      })
      .catch(() => {});
    return () => {
      mounted = false;
    };
  }, [initialLocale]);

  const setLocale = useCallback((nextLocale: Locale) => {
    setLocaleState(nextLocale);
    AsyncStorage.setItem(LOCALE_STORAGE_KEY, nextLocale).catch(() => {});
  }, []);

  const value = useMemo<I18nContextValue>(
    () => ({
      locale,
      setLocale,
      t: DICTIONARIES[locale] ?? en,
    }),
    [locale, setLocale]
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export const LocaleProvider = I18nProvider;

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}
