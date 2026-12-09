export type Lang = "en" | "vi";

/** The choices of the language item in a menu, each named in its own language. */
export const LANGUAGES: readonly { value: Lang; label: string }[] = [
  { value: "en", label: "English" },
  { value: "vi", label: "Tiếng Việt" },
];

const KEY = "design.lang";

function isLang(value: unknown): value is Lang {
  return value === "en" || value === "vi";
}

/** The language `?lang=` asks for, if it asks for one. */
export function langFromSearch(search: string): Lang | undefined {
  const value = new URLSearchParams(search).get("lang");
  return isLang(value) ? value : undefined;
}

/** The choice kept on this device; English when there is none or storage is closed. */
export function readLangPref(): Lang {
  try {
    const value = window.localStorage.getItem(KEY);
    return isLang(value) ? value : "en";
  } catch {
    return "en";
  }
}

export function writeLangPref(lang: Lang): void {
  try {
    window.localStorage.setItem(KEY, lang);
  } catch {
    // A private window keeps no choice: the language still changes for this visit.
  }
}
