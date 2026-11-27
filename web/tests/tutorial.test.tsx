import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, MemoryRouter, RouterProvider, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { GLOSSARY_TERMS, LEVEL_LABELS, TOPIC_LABELS, TUTORIAL_LESSONS, type TutorialBlock } from "../src/content/tutorial";
import { Tutorial } from "../src/pages/Tutorial";

const LESSONS = [...TUTORIAL_LESSONS].sort((a, b) => a.order - b.order);
const at = <T,>(list: readonly T[], i: number): T => {
  const v = list[i];
  if (v === undefined) throw new Error(`no item at ${i}`);
  return v;
};
const byId = (id: string) => LESSONS.find((l) => l.id === id)!;

function LocationProbe() {
  const location = useLocation();
  return <span data-testid="location">{location.search}</span>;
}

function renderTutorial(initial = "/tutorial") {
  return render(
    <MemoryRouter initialEntries={[initial]}>
      <Tutorial />
      <LocationProbe />
    </MemoryRouter>,
  );
}

const outline = () => screen.getByRole("navigation", { name: "Lesson outline" });
const outlineTitles = () => within(outline()).getAllByRole("button").map((b) => b.textContent ?? "");
const reader = () => screen.getByTestId("tutorial-reader");
const readerTitle = () => within(reader()).getByRole("heading", { level: 2 }).textContent;
const search = (value: string) => fireEvent.change(screen.getByLabelText("Search tutorial"), { target: { value } });
const level = (id: keyof typeof LEVEL_LABELS | "all") =>
  fireEvent.click(within(screen.getByRole("group", { name: "Level" })).getByRole("button", { name: id === "all" ? "All levels" : LEVEL_LABELS[id].label }));
const topic = (id: keyof typeof TOPIC_LABELS | "all") =>
  fireEvent.click(within(screen.getByRole("group", { name: "Topic" })).getByRole("button", { name: id === "all" ? "All topics" : TOPIC_LABELS[id].label }));
const titlesOf = (ls: typeof LESSONS) => ls.map((l) => expect.stringContaining(l.title));

afterEach(() => {
  setTransport(null);
  vi.restoreAllMocks();
});

describe("Tutorial navigation", () => {
  it("shows a Tutorial item in the Layout nav and opens /tutorial", async () => {
    const transport: Transport = {
      async run() {
        return { ok: true, schema: "vt.ok.v1", data: { version: "0", engine: "x", python: "3" } };
      },
      stream() {
        return { cancel() {}, done: Promise.resolve({ ok: true, schema: "vt.ok.v1", data: {} }) };
      },
    };
    setTransport(transport);
    const router = createMemoryRouter(
      [{ element: <Layout />, children: [{ path: "/", element: <div>home page</div> }, { path: "/tutorial", element: <Tutorial /> }] }],
      { initialEntries: ["/"] },
    );
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    expect(screen.getByText("home page")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /Tutorial/ });
    expect(link).toHaveAttribute("href", "/tutorial");

    fireEvent.click(link);

    expect(await screen.findByRole("heading", { level: 1, name: "Tutorial" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/tutorial");
    expect(link).toHaveAttribute("aria-current", "page");
    expect(outlineTitles()).toHaveLength(LESSONS.length);
  });
});

describe("Tutorial lessons", () => {
  it("lists every lesson in Basic -> Intermediate -> Advanced order and opens the first one", () => {
    renderTutorial();
    expect(outlineTitles()).toEqual(titlesOf(LESSONS));
    const groups = within(outline()).getAllByRole("group").map((g) => g.getAttribute("aria-label"));
    expect(groups).toEqual([LEVEL_LABELS.basic.label, LEVEL_LABELS.intermediate.label, LEVEL_LABELS.advanced.label]);
    expect(readerTitle()).toBe(at(LESSONS, 0).title);
    expect(screen.getByTestId("tutorial-count")).toHaveTextContent(`${LESSONS.length}/${LESSONS.length} lessons`);
  });

  it.each(["basic", "intermediate", "advanced"] as const)("filters by level %s", (id) => {
    renderTutorial();
    level(id);
    const expected = LESSONS.filter((l) => l.level === id);
    expect(expected.length).toBeGreaterThan(0);
    expect(outlineTitles()).toEqual(titlesOf(expected));
    expect(readerTitle()).toBe(at(expected, 0).title);
    level("all");
    expect(outlineTitles()).toHaveLength(LESSONS.length);
  });

  it.each(["platform", "quant", "usage"] as const)("filters by topic %s", (id) => {
    renderTutorial();
    topic(id);
    const expected = LESSONS.filter((l) => l.topic === id);
    expect(expected.length).toBeGreaterThan(0);
    expect(outlineTitles()).toEqual(titlesOf(expected));
    expect(readerTitle()).toBe(at(expected, 0).title);
  });

  it("combines level and topic filters and shows an empty state when nothing matches", () => {
    renderTutorial();
    level("advanced");
    topic("quant");
    expect(LESSONS.some((l) => l.level === "advanced" && l.topic === "quant")).toBe(false);
    expect(within(outline()).getByText("No lesson matches these filters.")).toBeInTheDocument();
    expect(screen.queryByTestId("tutorial-reader")).not.toBeInTheDocument();
    expect(screen.getByText("Pick a different level, topic or search to see lessons.")).toBeInTheDocument();
  });

  it("searches titles, summaries, key terms and block content, ignoring case and diacritics", () => {
    renderTutorial();
    const l6 = byId("06-advanced-cli-bots-automation");

    search(l6.title.toUpperCase());
    expect(outlineTitles()).toEqual([expect.stringContaining(l6.title)]);

    search(l6.summary);
    expect(outlineTitles()).toEqual([expect.stringContaining(l6.title)]);

    // diacritics folded: "toi uu hoa" matches "Tối ưu hoá"
    search("toi uu hoa");
    expect(outlineTitles()).toContainEqual(expect.stringContaining(byId("04-optimization-and-validation").title));

    // key terms
    const keyTerm = at(byId("05-paper-connectors-execution").keyTerms, 0);
    search(keyTerm);
    expect(outlineTitles()).toContainEqual(expect.stringContaining(byId("05-paper-connectors-execution").title));

    // content inside blocks (code, table cell, callout, terms and bullets)
    const probes: { lessonId: string; pick: (b: TutorialBlock) => string | undefined }[] = [
      { lessonId: "03-first-alpha-backtest", pick: (b) => (b.kind === "code" ? b.code.split("\n").find((l) => l.trim().length > 12)?.trim() : undefined) },
      { lessonId: "02-quant-foundations", pick: (b) => (b.kind === "table" ? b.rows[0]?.[0] : undefined) },
      { lessonId: "01-platform-architecture", pick: (b) => (b.kind === "callout" ? b.title : undefined) },
      { lessonId: "04-optimization-and-validation", pick: (b) => (b.kind === "terms" ? b.items[0]?.term : undefined) },
      { lessonId: "05-paper-connectors-execution", pick: (b) => (b.kind === "bullets" ? b.items[0] : undefined) },
    ];
    for (const { lessonId, pick } of probes) {
      const text = byId(lessonId).blocks.map(pick).find((t) => t);
      expect(text, lessonId).toBeTruthy();
      search(text!);
      expect(outlineTitles(), `${lessonId}: ${text}`).toContainEqual(expect.stringContaining(byId(lessonId).title));
    }

    search("zzz-no-such-lesson-zzz");
    expect(within(outline()).getByText("No lesson matches these filters.")).toBeInTheDocument();
    expect(screen.getByTestId("tutorial-count")).toHaveTextContent(`0/${LESSONS.length} lessons`);

    search("");
    expect(outlineTitles()).toHaveLength(LESSONS.length);
  });

  it("combines search with the level filter", () => {
    renderTutorial();
    search("backtest");
    const all = outlineTitles().length;
    expect(all).toBeGreaterThan(1);
    level("advanced");
    expect(outlineTitles().length).toBeLessThan(all);
    expect(outlineTitles().length).toBeLessThanOrEqual(1);
  });
});

describe("Tutorial reader", () => {
  it.each(LESSONS.map((l) => [l.id, l] as const))("renders every block of lesson %s", (_id, lesson) => {
    renderTutorial(`/tutorial?lesson=${lesson.id}`);
    const r = reader();
    expect(readerTitle()).toBe(lesson.title);
    expect(within(r).getByText(lesson.summary)).toBeInTheDocument();
    for (const k of lesson.keyTerms) expect(within(within(r).getByLabelText("Key terms")).getByText(k)).toBeInTheDocument();

    const count = (kind: TutorialBlock["kind"]) => lesson.blocks.filter((b) => b.kind === kind).length;
    expect(within(r).queryAllByTestId("tutorial-code")).toHaveLength(count("code"));
    expect(within(r).queryAllByTestId("tutorial-table")).toHaveLength(count("table"));
    expect(within(r).queryAllByTestId("tutorial-terms")).toHaveLength(count("terms"));
    // block headings are h3 (the lesson title is the only h2)
    expect(within(r).queryAllByRole("heading", { level: 3 })).toHaveLength(count("heading"));
    for (const tone of ["info", "tip", "warning"] as const) {
      expect(within(r).queryAllByTestId(`tutorial-callout-${tone}`)).toHaveLength(
        lesson.blocks.filter((b) => b.kind === "callout" && b.tone === tone).length,
      );
    }

    for (const b of lesson.blocks) {
      if (b.kind === "paragraph") expect(within(r).getAllByText(b.text).length).toBeGreaterThan(0);
      if (b.kind === "heading") expect(within(r).getAllByRole("heading", { level: 3, name: b.text }).length).toBeGreaterThan(0);
      if (b.kind === "bullets") for (const item of b.items) expect(within(r).getAllByText(item).length).toBeGreaterThan(0);
      if (b.kind === "callout") {
        const box = within(r).getAllByTestId(`tutorial-callout-${b.tone}`).find((n) => n.textContent?.includes(b.title));
        expect(box, b.title).toBeTruthy();
        expect(box).toHaveTextContent(b.text);
      }
      if (b.kind === "table") {
        const table = within(r).getAllByTestId("tutorial-table").find((t) => within(t).queryAllByRole("columnheader").map((h) => h.textContent).join("|") === b.headers.join("|"));
        expect(table, b.headers.join("|")).toBeTruthy();
        expect(within(table!).getAllByRole("row")).toHaveLength(b.rows.length + 1);
      }
      if (b.kind === "terms") for (const t of b.items) expect(within(r).getAllByText(t.term).length).toBeGreaterThan(0);
      if (b.kind === "code") {
        const fig = within(r).getAllByTestId("tutorial-code").find((f) => f.querySelector("code")?.textContent === b.code);
        expect(fig, b.title ?? b.language).toBeTruthy();
        expect(within(fig!).getByText(b.language)).toBeInTheDocument();
        expect(within(fig!).getByRole("button", { name: "Copy code" })).toBeInTheDocument();
        if (b.title) expect(within(fig!).getByText(b.title)).toBeInTheDocument();
      }
    }
  });

  it("covers every block kind and callout tone across the lessons", () => {
    const kinds = new Set(LESSONS.flatMap((l) => l.blocks.map((b) => b.kind)));
    expect([...kinds].sort()).toEqual(["bullets", "callout", "code", "heading", "paragraph", "table", "terms"]);
    const tones = new Set(LESSONS.flatMap((l) => l.blocks.flatMap((b) => (b.kind === "callout" ? [b.tone] : []))));
    expect(tones.size).toBeGreaterThan(0);
  });

  it("copies a code block to the clipboard and confirms it", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const lesson = LESSONS.find((l) => l.blocks.some((b) => b.kind === "code"))!;
    const code = lesson.blocks.find((b) => b.kind === "code") as Extract<TutorialBlock, { kind: "code" }>;
    renderTutorial(`/tutorial?lesson=${lesson.id}`);

    const fig = within(reader()).getAllByTestId("tutorial-code")[0]!;
    fireEvent.click(within(fig).getByRole("button", { name: "Copy code" }));

    await waitFor(() => expect(writeText).toHaveBeenCalledWith(code.code));
    expect(await within(fig).findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("does not claim success when the clipboard is unavailable", async () => {
    const writeText = vi.fn().mockRejectedValue(new Error("denied"));
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const lesson = LESSONS.find((l) => l.blocks.some((b) => b.kind === "code"))!;
    renderTutorial(`/tutorial?lesson=${lesson.id}`);

    const fig = within(reader()).getAllByTestId("tutorial-code")[0]!;
    fireEvent.click(within(fig).getByRole("button", { name: "Copy code" }));

    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(within(fig).getByRole("button", { name: "Copy code" })).toBeInTheDocument();
  });

  it("switches lessons from the outline and syncs ?lesson=", () => {
    renderTutorial();
    const target = at(LESSONS, 3);
    fireEvent.click(within(outline()).getByRole("button", { name: new RegExp(target.title.slice(0, 20).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")) }));
    expect(readerTitle()).toBe(target.title);
    expect(screen.getByTestId("location")).toHaveTextContent(`?lesson=${target.id}`);
    expect(within(outline()).getByRole("button", { name: new RegExp(target.title.slice(0, 20).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")) })).toHaveAttribute("aria-current", "true");
  });

  it("opens the deep-linked lesson on load and falls back to the first lesson for an unknown id", () => {
    const { unmount } = renderTutorial(`/tutorial?lesson=${at(LESSONS, 4).id}`);
    expect(readerTitle()).toBe(at(LESSONS, 4).title);
    unmount();
    renderTutorial("/tutorial?lesson=does-not-exist");
    expect(readerTitle()).toBe(at(LESSONS, 0).title);
  });

  it("walks through all lessons with Next and Previous and disables the ends", () => {
    renderTutorial();
    const prev = () => within(reader()).getByRole("button", { name: /Previous/ });
    const next = () => within(reader()).getByRole("button", { name: /Next/ });
    expect(prev()).toBeDisabled();
    for (let i = 1; i < LESSONS.length; i++) {
      fireEvent.click(next());
      expect(readerTitle()).toBe(at(LESSONS, i).title);
      expect(screen.getByTestId("location")).toHaveTextContent(`?lesson=${at(LESSONS, i).id}`);
    }
    expect(next()).toBeDisabled();
    fireEvent.click(prev());
    expect(readerTitle()).toBe(at(LESSONS, LESSONS.length - 2).title);
  });

  it("limits Next and Previous to the filtered lessons", () => {
    renderTutorial();
    level("intermediate");
    const inter = LESSONS.filter((l) => l.level === "intermediate");
    expect(inter.length).toBeGreaterThan(1);
    const next = within(reader()).getByRole("button", { name: /Next/ });
    fireEvent.click(next);
    expect(readerTitle()).toBe(at(inter, 1).title);
  });
});

describe("Tutorial names", () => {
  const codeOf = (id: string) => byId(id).blocks.flatMap((b) => (b.kind === "code" ? [b.code] : [])).join("\n");

  it("never names the old product, command or repositories", () => {
    const text = JSON.stringify([TUTORIAL_LESSONS, GLOSSARY_TERMS, LEVEL_LABELS, TOPIC_LABELS]);
    expect(text).not.toMatch(/\bpbt\b|\bVectorTrading\b|Polars Trading|(?<![\w-])(exec|connector)-contrib\b|EquitySI\/vector-trading(?![\w-])/);
  });

  it("teaches vth commands and the renamed repositories", () => {
    expect(codeOf("01-platform-architecture")).toContain("vth version");
    expect(codeOf("03-first-alpha-backtest")).toContain("vth backtest --alpha sample_momentum --dataset sample_panel --profile binance_spot");
    expect(codeOf("05-paper-connectors-execution")).toContain("vth paper start --alpha sample_momentum");
    expect(codeOf("06-advanced-cli-bots-automation")).toContain("vth bots schedules runs momentum-specialist");
    expect(byId("01-platform-architecture").keyTerms).toContain("vth");
    expect(byId("06-advanced-cli-bots-automation").keyTerms).toEqual(expect.arrayContaining(["vth", "vth-exec-contrib"]));
    expect(LESSONS.map((l) => l.title)).toContainEqual(expect.stringContaining("Vector Trading Harness"));
  });
});

describe("Quant Glossary", () => {
  it("switches to the glossary and renders every term with its original English term", () => {
    renderTutorial();
    fireEvent.click(screen.getByRole("tab", { name: /Quant Glossary/ }));
    expect(screen.getByTestId("location")).toHaveTextContent("view=glossary");
    expect(screen.queryByTestId("tutorial-reader")).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Level" })).not.toBeInTheDocument();

    const items = screen.getAllByTestId("glossary-item");
    expect(items).toHaveLength(GLOSSARY_TERMS.length);
    expect(items.map((i) => within(i).getByRole("heading", { level: 3 }).textContent)).toEqual(GLOSSARY_TERMS.map((g) => g.term));
    const alpha = at(items, 0);
    expect(alpha).toHaveTextContent(at(GLOSSARY_TERMS, 0).meaning);
    expect(alpha).toHaveTextContent(at(GLOSSARY_TERMS, 0).notes!);
    expect(screen.getByTestId("tutorial-count")).toHaveTextContent(`${GLOSSARY_TERMS.length}/${GLOSSARY_TERMS.length} terms`);
  });

  it("filters the glossary by search and topic", () => {
    renderTutorial("/tutorial?view=glossary");
    const headings = () => screen.queryAllByTestId("glossary-item").map((i) => within(i).getByRole("heading", { level: 3 }).textContent);

    search("twap");
    expect(headings()).toEqual(["TWAP"]);

    search("sổ lệnh"); // inside a meaning
    expect(headings().length).toBeGreaterThan(1);
    expect(headings()).toEqual(GLOSSARY_TERMS.filter((g) => g.meaning.includes("sổ lệnh")).map((g) => g.term));

    search("so lenh"); // diacritics folded
    expect(headings()).toEqual(GLOSSARY_TERMS.filter((g) => g.meaning.includes("sổ lệnh")).map((g) => g.term));

    search("register_alpha"); // inside notes
    expect(headings()).toEqual(["alpha"]);

    search("");
    topic("platform");
    expect(headings()).toEqual(GLOSSARY_TERMS.filter((g) => g.topic === "platform").map((g) => g.term));

    search("zzz-no-term-zzz");
    expect(screen.getByText("No glossary term matches these filters.")).toBeInTheDocument();
  });

  it("returns to the lessons from the glossary tab", () => {
    renderTutorial("/tutorial?view=glossary");
    fireEvent.click(screen.getByRole("tab", { name: /Lessons/ }));
    expect(screen.queryByTestId("glossary-item")).not.toBeInTheDocument();
    expect(readerTitle()).toBe(at(LESSONS, 0).title);
    expect(screen.getByTestId("location")).not.toHaveTextContent("view=");
  });
});
