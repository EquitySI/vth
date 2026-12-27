// The language of the app. Its texts are in the catalog (`src/design/i18n/vi/`), where the English text is the key.

export type Locale = "en" | "vi";

export const DEFAULT_LOCALE: Locale = "en";
export const SUPPORTED_LOCALES: readonly Locale[] = ["en", "vi"] as const;
export const LOCALE_STORAGE_KEY = "vt-mobile-locale";

export interface I18nContextValue {
  locale: Locale;
  setLocale: (locale: Locale) => void;
}
