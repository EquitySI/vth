import { describe, expect, it } from "vitest";
import { courseOf, LESSON_IDS } from "./content";
import {
  GLOSSARY,
  MAX_HITS,
  addressOf,
  drawn,
  highlight,
  hrefOf,
  lettersOf,
  linkTerms,
  markRead,
  matches,
  nextLesson,
  normalized,
  outlineOf,
  percentRead,
  search,
  shortTitle,
  snippetOf,
  termPattern,
  viewOf,
} from "./tutorial";

const en = courseOf("en");
const vi = courseOf("vi");

describe("the address", () => {
  it("is /tutorial for the first lesson and keeps only what is set", () => {
    expect(hrefOf({})).toBe("/tutorial");
    expect(hrefOf({ lesson: "02-quant-foundations" })).toBe("/tutorial?lesson=02-quant-foundations");
    expect(hrefOf({ lesson: GLOSSARY, term: "sharpe-ratio", q: "" })).toBe("/tutorial?lesson=glossary&term=sharpe-ratio");
    expect(addressOf(new URLSearchParams("lesson=a&term=b&q=c"))).toEqual({ lesson: "a", term: "b", q: "c" });
    expect(addressOf(new URLSearchParams(""))).toEqual({ lesson: "", term: "", q: "" });
  });

  it("opens the first lesson when it is empty or names none, the glossary, or the results of a search", () => {
    const first = en.lessons[0];
    expect(viewOf(en, { lesson: "", term: "", q: "" })).toEqual({ kind: "lesson", lesson: first, term: "" });
    expect(viewOf(en, { lesson: "nope", term: "", q: "" }).kind).toBe("lesson");
    expect(viewOf(en, { lesson: "05-paper-connectors-execution", term: "ioc", q: "" })).toMatchObject({ kind: "lesson", term: "ioc" });
    expect(viewOf(en, { lesson: GLOSSARY, term: "", q: "" }).kind).toBe("glossary");
    expect(viewOf(en, { lesson: "", term: "", q: " drawdown " })).toEqual({ kind: "search", q: "drawdown" });
    // The glossary filters itself: the search does not take it over.
    expect(viewOf(en, { lesson: GLOSSARY, term: "", q: "bar" })).toEqual({ kind: "glossary", term: "", q: "bar" });
  });
});

describe("what is read", () => {
  const ids = [...LESSON_IDS];

  it("keeps the order of the lessons and drops what is no lesson", () => {
    expect(normalized({ read: ["04-optimization-and-validation", "x", "01-platform-architecture", "01-platform-architecture"] }, ids).read).toEqual([
      "01-platform-architecture",
      "04-optimization-and-validation",
    ]);
  });

  it("marks and unmarks a lesson, and counts the percent", () => {
    let progress = markRead({ read: [] }, ids, "03-first-alpha-backtest", true);
    progress = markRead(progress, ids, "01-platform-architecture", true);
    expect(progress.read).toEqual(["01-platform-architecture", "03-first-alpha-backtest"]);
    expect(percentRead(progress, ids)).toBe(33);
    expect(markRead(progress, ids, "01-platform-architecture", false).read).toEqual(["03-first-alpha-backtest"]);
    expect(percentRead({ read: ids }, ids)).toBe(100);
    expect(percentRead({ read: [] }, [])).toBe(0);
  });

  it("leads from a lesson to the next, and the last has none", () => {
    expect(nextLesson(en, "01-platform-architecture")?.order).toBe(2);
    expect(nextLesson(en, "06-advanced-cli-bots-automation")).toBeNull();
    expect(nextLesson(en, "nope")).toBeNull();
  });
});

describe("the words that open a definition", () => {
  const pattern = termPattern(en.glossary);

  it("link a term once, whatever the case, and keep the text around it", () => {
    const seen = new Set<string>();
    const parts = linkTerms("The Sharpe ratio and the sharpe ratio, then a backtest.", en.glossary, pattern, seen);
    expect(parts.map((part) => part.text).join("")).toBe("The Sharpe ratio and the sharpe ratio, then a backtest.");
    expect(parts.filter((part) => part.term).map((part) => part.term?.id)).toEqual(["sharpe-ratio", "backtest"]);
    // The second mention in the lesson is plain.
    expect(linkTerms("Another Sharpe ratio.", en.glossary, pattern, seen).some((part) => part.term)).toBe(false);
  });

  it("take a plural s, and never a part of another word", () => {
    const parts = linkTerms("Two alphas; register_alpha; alphabet.", en.glossary, pattern, new Set());
    expect(parts.filter((part) => part.term).map((part) => part.text)).toEqual(["alphas"]);
  });

  it("leave an everyday word alone", () => {
    const text = "Take the order, join the queue, fill the bar, a live position.";
    expect(linkTerms(text, en.glossary, pattern, new Set()).some((part) => part.term)).toBe(false);
  });

  it("are drawn in paragraphs and bullets of a lesson, never in code, headings or tables", () => {
    const lesson = en.lessons[1] ?? en.lessons[0];
    if (!lesson) {
      throw new Error("no lesson");
    }
    const blocks = drawn(lesson, en.glossary);
    expect(blocks).toHaveLength(lesson.blocks.length);
    const linked = blocks.flatMap((block) => (block.kind === "paragraph" ? block.parts : block.kind === "bullets" ? block.items.flat() : [])).filter((part) => part.term);
    expect(linked.length).toBeGreaterThan(2);
    expect(new Set(linked.map((part) => part.term?.id)).size).toBe(linked.length);
    for (const block of blocks) {
      if (block.kind === "heading") {
        expect(block.id).toMatch(/^02-quant-foundations-h\d+$/);
      }
    }
  });

  it("find the English terms inside Vietnamese text", () => {
    const parts = linkTerms("Chạy backtest với alpha và xem max drawdown.", vi.glossary, termPattern(vi.glossary), new Set());
    expect(parts.filter((part) => part.term).map((part) => part.term?.id)).toEqual(["backtest", "alpha", "max-drawdown"]);
  });

  it("has an anchor for each heading of a lesson, in order", () => {
    for (const lesson of en.lessons) {
      const outline = outlineOf(lesson);
      expect(outline.length).toBe(lesson.blocks.filter((block) => block.kind === "heading").length);
      expect(outline.map((item) => item.id)).toEqual(drawn(lesson, en.glossary).flatMap((block) => (block.kind === "heading" ? [block.id] : [])));
    }
  });
});

describe("the glossary's letters", () => {
  it("group the terms under A to Z in order, and every term is under one", () => {
    const groups = lettersOf(en.glossary);
    expect(groups.map((group) => group.letter)).toEqual([...groups.map((group) => group.letter)].sort());
    expect(groups.flatMap((group) => group.items)).toHaveLength(66);
    for (const group of groups) {
      for (const item of group.items) {
        expect(item.term.charAt(0).toUpperCase()).toBe(group.letter);
      }
    }
  });
});

describe("search", () => {
  it("finds a term and the lessons that say it, terms first", () => {
    const { hits, total } = search(en, "drawdown");
    expect(total).toBeGreaterThan(3);
    expect(hits[0]?.kind).toBe("term");
    expect(hits.some((hit) => hit.kind === "lesson" && hit.lesson.id === "02-quant-foundations")).toBe(true);
  });

  it("never gives more than 50 results, and says how many there were", () => {
    const { hits, total } = search(en, "a");
    expect(hits).toHaveLength(MAX_HITS);
    expect(total).toBeGreaterThan(MAX_HITS);
  });

  it("finds nothing for what is not there, and nothing for an empty search", () => {
    expect(search(en, "zzzz")).toEqual({ hits: [], total: 0 });
    expect(search(en, "   ")).toEqual({ hits: [], total: 0 });
  });

  it("reads Vietnamese without its accents", () => {
    expect(matches("Nền tảng Quant Trading", "nen tang")).toBe(true);
    expect(matches("Độ trượt giá", "do truot")).toBe(true);
    expect(search(vi, "do truot gia").total).toBeGreaterThan(0);
  });

  it("marks the matches in a text, whatever the case, and keeps every letter", () => {
    const runs = highlight("The Sharpe ratio and the SHARPE", "sharpe");
    expect(runs.map((run) => run.text).join("")).toBe("The Sharpe ratio and the SHARPE");
    expect(runs.filter((run) => run.hit).map((run) => run.text)).toEqual(["Sharpe", "SHARPE"]);
    expect(highlight("Nothing", "")).toEqual([{ text: "Nothing", hit: false }]);
    expect(highlight("Độ trượt giá", "trượt").filter((run) => run.hit)).toEqual([{ text: "trượt", hit: true }]);
  });

  it("cuts a long text to a line around the match", () => {
    const long = `${"word ".repeat(60)}needle ${"tail ".repeat(60)}`;
    const line = snippetOf(long, "needle");
    expect(line.length).toBeLessThan(160);
    expect(line).toContain("needle");
    expect(snippetOf("short", "short")).toBe("short");
  });
});

describe("a lesson's short name", () => {
  it("is what comes before the colon, or the title without its parenthesis", () => {
    expect(shortTitle("Your first backtest: from a dataset to the results")).toBe("Your first backtest");
    expect(shortTitle("Kiến trúc nền tảng Vector Trading Harness (Rust Core, Python Alphas)")).toBe("Kiến trúc nền tảng Vector Trading Harness");
    expect(shortTitle("Glossary")).toBe("Glossary");
    expect(shortTitle("A: b")).toBe("A: b");
  });

  it("is shorter than the title for every lesson, in both languages", () => {
    for (const course of [en, vi]) {
      for (const lesson of course.lessons) {
        expect(shortTitle(lesson.title).length, lesson.id).toBeLessThanOrEqual(lesson.title.length);
        expect(shortTitle(lesson.title).length, lesson.id).toBeLessThan(60);
      }
    }
  });
});
