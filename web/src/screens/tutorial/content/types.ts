// The data of the Tutorial (PC only): six lessons, from the basics to the advanced, and a glossary of 66 terms, in
// English and in Vietnamese. The lessons are the product's own text, bundled with the app: reading them sends no
// command and fetches nothing. What the person has read is the screen's only state, kept on the device like the
// workspace session.

export type TutorialLang = "en" | "vi";

export type TutorialLevel = "basic" | "intermediate" | "advanced";

export type TutorialTopic = "platform" | "quant" | "usage";

/** What a callout is: a tip, a warning, a plain note or a worked example. */
export type CalloutTone = "info" | "tip" | "warning" | "example";

export type TutorialBlock =
  | { kind: "paragraph"; text: string }
  | { kind: "heading"; text: string }
  | { kind: "bullets"; items: string[] }
  | { kind: "code"; language: "bash" | "python" | "yaml" | "toml" | "json"; title?: string; code: string }
  | { kind: "callout"; tone: CalloutTone; title: string; text: string }
  | { kind: "table"; headers: string[]; rows: string[][] }
  | { kind: "terms"; items: { term: string; meaning: string }[] };

export interface TutorialLesson {
  /** "01-platform-architecture": the same in both languages, and the address's `lesson=`. */
  id: string;
  /** 1 to 6: the number "Used in lesson N" shows. */
  order: number;
  title: string;
  summary: string;
  level: TutorialLevel;
  topic: TutorialTopic;
  /** Minutes to read it, as the lesson says. */
  readMinutes: number;
  /** The terms the lesson leans on: a glossary term by its name, or a command or a word of its own. */
  keyTerms: string[];
  blocks: TutorialBlock[];
}

export interface GlossaryItem {
  /** "sharpe-ratio": the same in both languages, and the address's `term=`. */
  id: string;
  /** The term as the trade writes it, in the original language in both. */
  term: string;
  topic: TutorialTopic;
  meaning: string;
  notes?: string;
}

export interface TutorialCourse {
  lang: TutorialLang;
  levels: Record<TutorialLevel, { label: string; description: string }>;
  topics: Record<TutorialTopic, { label: string; description: string }>;
  /** In reading order. */
  lessons: TutorialLesson[];
  /** In alphabetical order of the term. */
  glossary: GlossaryItem[];
  /** Ids of lessons this language does not have yet: they are shown in the other language, with a notice. */
  untranslated?: string[] | undefined;
}

/** The lessons the person marked as read, in the order of the lessons. Stored on the device under `vt-tutorial`. */
export interface TutorialProgress {
  read: string[];
}

export interface TutorialApi {
  progress: () => TutorialProgress;
  save: (progress: TutorialProgress) => void;
  /** The course in a language. The lessons are bundled with the screen, so the app's answer is at once; the view
   * still draws the loading, slow and error states of a promise. */
  course: (lang: TutorialLang, signal?: AbortSignal) => Promise<TutorialCourse>;
}
