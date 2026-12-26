import type { HarnessModel, HarnessRow } from "../../design/contract/providers";

// The words and the data of the model sheet: the harnesses with their models, and the reasoning levels a model has, each
// with one line that says what it means.

/** What a chat answers with. */
export interface EngineChoice {
  harness: string;
  /** null: the harness's own default. */
  model: string | null;
  /** null: the model has no reasoning level, or takes its own. */
  level: string | null;
}

const LEVELS: Readonly<Record<string, { name: string; line: string }>> = {
  off: { name: "Off", line: "Answers at once, without reasoning" },
  minimal: { name: "Minimal", line: "A moment of thought" },
  low: { name: "Low", line: "Quick; for simple questions" },
  medium: { name: "Medium", line: "Balanced; for everyday work" },
  high: { name: "High", line: "Thinks longer; for hard problems" },
  xhigh: { name: "Very high", line: "Thinks much longer; slower" },
  max: { name: "Max", line: "Thinks longest; slow and costly" },
};

/** A level the app has no words for is shown as the harness calls it. */
export const levelName = (level: string): string => LEVELS[level]?.name ?? level;
export const levelLine = (level: string): string | undefined => LEVELS[level]?.line;

export const harnessIn = (harnesses: readonly HarnessRow[], id: string): HarnessRow | null => harnesses.find((entry) => entry.id === id) ?? null;

/** The model that is named, else the harness's own default; null while its models are not known. */
export function modelIn(harness: HarnessRow | null, id: string | null): HarnessModel | null {
  const models = harness?.models ?? [];
  return models.find((entry) => entry.id === id) ?? models.find((entry) => entry.isDefault) ?? models[0] ?? null;
}

/** The level for a model: the wanted one when the model has it, else its own. */
export const levelIn = (model: HarnessModel | null, wanted: string | null): string | null =>
  wanted !== null && model?.levels.includes(wanted) ? wanted : (model?.defaultLevel ?? null);
