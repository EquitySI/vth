export type Lang = "en" | "vi";

/** The choices of the language item in a menu, each named in its own language. */
export const LANGUAGES: readonly { value: Lang; label: string }[] = [
  { value: "en", label: "English" },
  { value: "vi", label: "Tiếng Việt" },
];
