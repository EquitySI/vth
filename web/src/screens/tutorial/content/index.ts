import type { GlossaryItem, TutorialCourse, TutorialLang, TutorialLesson } from "./types";
import { glossaryEn } from "./en/glossary";
import { levelsEn, topicsEn } from "./en/labels";
import { lesson01PlatformArchitecture as en01 } from "./en/01-platform-architecture";
import { lesson02QuantFoundations as en02 } from "./en/02-quant-foundations";
import { lesson03FirstAlphaBacktest as en03 } from "./en/03-first-alpha-backtest";
import { lesson04OptimizationAndValidation as en04 } from "./en/04-optimization-and-validation";
import { lesson05PaperConnectorsExecution as en05 } from "./en/05-paper-connectors-execution";
import { lesson06AdvancedCliBotsAutomation as en06 } from "./en/06-advanced-cli-bots-automation";
import { glossaryVi } from "./vi/glossary";
import { levelsVi, topicsVi } from "./vi/labels";
import { lesson01PlatformArchitecture as vi01 } from "./vi/01-platform-architecture";
import { lesson02QuantFoundations as vi02 } from "./vi/02-quant-foundations";
import { lesson03FirstAlphaBacktest as vi03 } from "./vi/03-first-alpha-backtest";
import { lesson04OptimizationAndValidation as vi04 } from "./vi/04-optimization-and-validation";
import { lesson05PaperConnectorsExecution as vi05 } from "./vi/05-paper-connectors-execution";
import { lesson06AdvancedCliBotsAutomation as vi06 } from "./vi/06-advanced-cli-bots-automation";

// The course in both languages: six lessons (three basic, two intermediate, one advanced, by their own
// level field) and 66 glossary terms. The Vietnamese is the product's own text; the English is written from it. Both
// have the same lesson ids and the same term ids, so an address means the same thing in either.

export type { GlossaryItem, TutorialCourse, TutorialLang, TutorialLesson } from "./types";

const LESSONS: Record<TutorialLang, TutorialLesson[]> = {
  en: [en01, en02, en03, en04, en05, en06],
  vi: [vi01, vi02, vi03, vi04, vi05, vi06],
};

/** The order the glossary is read in: by the term as written, letters before anything else. */
export function compareTerms(a: GlossaryItem, b: GlossaryItem): number {
  const x = a.term.toLowerCase();
  const y = b.term.toLowerCase();
  return x < y ? -1 : x > y ? 1 : 0;
}

/** A course in `lang`: a lesson that language does not have yet is the other language's, and is listed as untranslated. */
export function assemble(lang: TutorialLang, own: readonly TutorialLesson[], other: readonly TutorialLesson[]): TutorialCourse {
  const ids = [...new Set([...other, ...own].map((lesson) => lesson.id))];
  const lessons = ids.flatMap((id) => {
    const found = own.find((lesson) => lesson.id === id) ?? other.find((lesson) => lesson.id === id);
    return found ? [found] : [];
  });
  const untranslated = ids.filter((id) => !own.some((lesson) => lesson.id === id));
  return {
    lang,
    levels: lang === "en" ? levelsEn : levelsVi,
    topics: lang === "en" ? topicsEn : topicsVi,
    lessons: lessons.sort((a, b) => a.order - b.order),
    glossary: [...(lang === "en" ? glossaryEn : glossaryVi)].sort(compareTerms),
    ...(untranslated.length > 0 ? { untranslated } : {}),
  };
}

const COURSES: Record<TutorialLang, TutorialCourse> = {
  en: assemble("en", LESSONS.en, LESSONS.vi),
  vi: assemble("vi", LESSONS.vi, LESSONS.en),
};

export function courseOf(lang: TutorialLang): TutorialCourse {
  return COURSES[lang];
}

/** The ids of the lessons in reading order: the same in both languages. */
export const LESSON_IDS: readonly string[] = LESSONS.en.map((lesson) => lesson.id);
