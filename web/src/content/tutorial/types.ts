export type TutorialLevel = "basic" | "intermediate" | "advanced";

export type TutorialTopic = "platform" | "quant" | "usage";

export type TutorialBlock =
  | { kind: "paragraph"; text: string }
  | { kind: "heading"; text: string }
  | { kind: "bullets"; items: string[] }
  | { kind: "code"; language: "bash" | "python" | "yaml" | "toml" | "json"; title?: string; code: string }
  | { kind: "callout"; tone: "info" | "tip" | "warning"; title: string; text: string }
  | { kind: "table"; headers: string[]; rows: string[][] }
  | { kind: "terms"; items: { term: string; meaning: string }[] };

export interface TutorialLesson {
  id: string;
  order: number;
  title: string;
  summary: string;
  level: TutorialLevel;
  topic: TutorialTopic;
  readMinutes: number;
  keyTerms: string[];
  blocks: TutorialBlock[];
}

export interface GlossaryItem {
  term: string;
  topic: TutorialTopic;
  meaning: string;
  notes?: string;
}
