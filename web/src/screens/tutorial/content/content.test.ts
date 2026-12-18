import { describe, expect, it } from "vitest";
import type { TutorialBlock } from "./types";
import { assemble, compareTerms, courseOf, LESSON_IDS } from ".";
import { usedIn } from "../tutorial";

// The course in both languages: the same six lessons and the same 66 terms, so an address means the same thing in
// either, and nothing is left untranslated.

const en = courseOf("en");
const vi = courseOf("vi");

const kinds = (blocks: readonly TutorialBlock[]) => blocks.map((block) => block.kind);

describe("lessons", () => {
  it("are the same six in both languages, in the same order", () => {
    expect(LESSON_IDS).toHaveLength(6);
    expect(en.lessons.map((lesson) => lesson.id)).toEqual([...LESSON_IDS]);
    expect(vi.lessons.map((lesson) => lesson.id)).toEqual([...LESSON_IDS]);
    expect(en.lessons.map((lesson) => lesson.order)).toEqual([1, 2, 3, 4, 5, 6]);
  });

  it("have three basic, two intermediate and one advanced", () => {
    const count = (level: string) => en.lessons.filter((lesson) => lesson.level === level).length;
    expect([count("basic"), count("intermediate"), count("advanced")]).toEqual([3, 2, 1]);
    for (const [at, lesson] of en.lessons.entries()) {
      const other = vi.lessons[at];
      expect(other?.level).toBe(lesson.level);
      expect(other?.topic).toBe(lesson.topic);
      expect(other?.readMinutes).toBe(lesson.readMinutes);
    }
  });

  it("have the same blocks in both languages, with the same tables and code", () => {
    for (const [at, lesson] of en.lessons.entries()) {
      const other = vi.lessons[at];
      expect(kinds(other?.blocks ?? []), lesson.id).toEqual(kinds(lesson.blocks));
      lesson.blocks.forEach((block, index) => {
        const twin = other?.blocks[index];
        if (block.kind === "table" && twin?.kind === "table") {
          expect(twin.headers, `${lesson.id} table ${index}`).toHaveLength(block.headers.length);
          expect(twin.rows, `${lesson.id} table ${index}`).toHaveLength(block.rows.length);
        }
        if (block.kind === "bullets" && twin?.kind === "bullets") {
          expect(twin.items, `${lesson.id} bullets ${index}`).toHaveLength(block.items.length);
        }
        if (block.kind === "terms" && twin?.kind === "terms") {
          expect(twin.items.map((item) => item.term), `${lesson.id} terms ${index}`).toEqual(block.items.map((item) => item.term));
        }
        if (block.kind === "callout" && twin?.kind === "callout") {
          expect(twin.tone, `${lesson.id} callout ${index}`).toBe(block.tone);
        }
        if (block.kind === "code" && twin?.kind === "code") {
          expect(twin.language).toBe(block.language);
        }
      });
    }
  });

  it("are long enough to be lessons, and the English is not the Vietnamese", () => {
    for (const [at, lesson] of en.lessons.entries()) {
      const words = lesson.blocks.flatMap((block) => (block.kind === "paragraph" ? [block.text] : block.kind === "bullets" ? block.items : [])).join(" ").split(/\s+/);
      expect(words.length, lesson.id).toBeGreaterThan(150);
      expect(lesson.title).not.toBe(vi.lessons[at]?.title);
      expect(lesson.summary).not.toBe(vi.lessons[at]?.summary);
    }
  });

  it("send nothing and name no address outside the app", () => {
    const text = JSON.stringify([en, vi]);
    expect(text).not.toMatch(/https?:\/\//);
  });
});

describe("glossary", () => {
  it("has 66 terms in both languages, with the same ids", () => {
    expect(en.glossary).toHaveLength(66);
    expect(vi.glossary).toHaveLength(66);
    expect(en.glossary.map((item) => item.id)).toEqual(vi.glossary.map((item) => item.id));
    expect(new Set(en.glossary.map((item) => item.id)).size).toBe(66);
  });

  it("keeps the term in the original language, in both", () => {
    for (const [at, item] of en.glossary.entries()) {
      expect(vi.glossary[at]?.term).toBe(item.term);
      expect(item.meaning.length).toBeGreaterThan(20);
      expect(item.meaning).not.toBe(vi.glossary[at]?.meaning);
    }
  });

  it("is in alphabetical order, whatever the case", () => {
    for (const course of [en, vi]) {
      const sorted = [...course.glossary].sort(compareTerms).map((item) => item.id);
      expect(course.glossary.map((item) => item.id)).toEqual(sorted);
      const words = course.glossary.map((item) => item.term.toLowerCase());
      expect(words).toEqual([...words].sort());
    }
    expect(en.glossary[0]?.term).toBe("Agent Chat");
  });

  it("names a topic that exists", () => {
    for (const item of en.glossary) {
      expect(Object.keys(en.topics)).toContain(item.topic);
    }
  });

  it("lists, for each term, the lessons that use it, and every one is a lesson", () => {
    for (const course of [en, vi]) {
      const used = usedIn(course);
      expect(used.size).toBe(66);
      const orders = course.lessons.map((lesson) => lesson.order);
      for (const [id, lessons] of used) {
        expect(course.glossary.some((item) => item.id === id), id).toBe(true);
        for (const order of lessons) {
          expect(orders, `${id} in lesson ${order}`).toContain(order);
        }
        expect(lessons, id).toEqual([...new Set(lessons)].sort((a, b) => a - b));
      }
      // Most terms are used somewhere: a glossary of words no lesson says is not worth reading.
      expect([...used.values()].filter((lessons) => lessons.length > 0).length).toBeGreaterThan(50);
    }
  });

  it("is used in the same lessons in both languages for the terms the key lists name", () => {
    const first = usedIn(en);
    const second = usedIn(vi);
    for (const [id, lessons] of first) {
      // The key terms are the same list in both; a term the text links may differ with the words around it.
      const keyed = en.lessons.filter((lesson) => lesson.keyTerms.some((key) => key.toLowerCase().replace(/[^a-z0-9]+/g, "-") === id)).map((lesson) => lesson.order);
      for (const order of keyed) {
        expect(lessons).toContain(order);
        expect(second.get(id)).toContain(order);
      }
    }
  });
});

describe("a language that misses a lesson", () => {
  it("shows the other language's lesson and says so", () => {
    const course = assemble("vi", vi.lessons.slice(0, 5), en.lessons);
    expect(course.lessons).toHaveLength(6);
    expect(course.untranslated).toEqual(["06-advanced-cli-bots-automation"]);
    expect(course.lessons[5]?.title).toBe(en.lessons[5]?.title);
  });

  it("says nothing when no lesson is missing", () => {
    expect(en.untranslated).toBeUndefined();
    expect(vi.untranslated).toBeUndefined();
  });
});
