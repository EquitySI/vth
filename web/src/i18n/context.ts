import { createContext, createElement, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { readLangPref, writeLangPref, type Lang } from "./lang";
import { fill, translate } from "./translate";
import { vi } from "./vi";

// No JSX in this file: the JSX runtime reads these contexts, and it cannot be built with itself.

export interface LanguageState {
  lang: Lang;
  /** Change the language and keep the choice on this device. */
  setLang: (lang: Lang) => void;
}

export const LanguageContext = createContext<LanguageState>({ lang: "en", setLang: () => undefined });

/** `initial` wins over the choice kept on this device: `?lang=` and the gallery use it. */
export function LanguageProvider({ initial, children }: { initial?: Lang | undefined; children?: ReactNode }) {
  const [lang, setState] = useState<Lang>(() => initial ?? readLangPref());
  const setLang = useCallback((next: Lang) => {
    setState(next);
    writeLangPref(next);
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  const value = useMemo(() => ({ lang, setLang }), [lang, setLang]);
  return createElement(LanguageContext.Provider, { value }, children);
}

export function useLang(): LanguageState {
  return useContext(LanguageContext);
}

/** For a text that never reaches the page as an element's own (the document title) or that is put together from
 * parts. `t("{} and {}", a, b)` looks the template up and translates each value that is in the catalog. */
export type Translate = (text: string, ...values: string[]) => string;

export function useT(): Translate {
  const { lang } = useContext(LanguageContext);
  return useCallback<Translate>(
    (text, ...values) => {
      if (values.length === 0) {
        return translate(text, lang);
      }
      const template = lang === "vi" ? (vi[text] ?? text) : text;
      return fill(template, values.map((value) => translate(value, lang)));
    },
    [lang],
  );
}
