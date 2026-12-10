import { useCallback } from "react";
import { useI18n } from "../../i18n";
import type { Lang } from "./lang";
import { fill, translate } from "./translate";
import { vi } from "./vi";

// No JSX in this file: the JSX runtime reads this language, and it cannot be built with itself.
//
// The language is the app's: `useI18n().locale` of `src/i18n/`. The design's own provider and its kept choice
// are not here; the app keeps the person's language in its I18nProvider.

export interface LanguageState {
  lang: Lang;
  /** Change the language and keep the choice on this device. */
  setLang: (lang: Lang) => void;
}

export function useLang(): LanguageState {
  const { locale, setLocale } = useI18n();
  return { lang: locale, setLang: setLocale };
}

/** For a text that never reaches the page as an element's own or that is put together from parts.
 * `t("{} and {}", a, b)` looks the template up and translates each value that is in the catalog. */
export type Translate = (text: string, ...values: string[]) => string;

export function useT(): Translate {
  const { locale } = useI18n();
  return useCallback<Translate>(
    (text, ...values) => {
      if (values.length === 0) {
        return translate(text, locale);
      }
      const template = locale === "vi" ? (vi[text] ?? text) : text;
      return fill(
        template,
        values.map((value) => translate(value, locale)),
      );
    },
    [locale],
  );
}
