import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { I18nBridge } from "../src/i18n";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { readProgress, Tutorial, TUTORIAL_KEY, tutorialApi } from "../src/pages/Tutorial";
import { systemRoutes } from "../src/routes/system";
import { courseOf, LESSON_IDS } from "../src/screens/tutorial/content";
import { missing, textsOf } from "./i18n-words";

// The Tutorial page in the app (S-33, `/tutorial`): the bundled course in the app's language, what is read kept on this
// device, and nothing sent: no command and no request.

let runs: string[][] = [];
const transport: Transport = {
  async run(argv): Promise<Envelope> {
    runs.push(argv);
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream(argv) {
    runs.push(argv);
    return { cancel() {}, done: Promise.resolve({ ok: false, schema: "vt.error.v1" }) };
  },
};
const fetched = vi.fn();

beforeEach(() => {
  runs = [];
  localStorage.clear();
  setTransport(transport);
  fetched.mockReset();
  vi.stubGlobal("fetch", fetched);
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function page(locale: "en" | "vi" = "en", at = "/tutorial") {
  localStorage.setItem(LOCALE_KEY, locale);
  const router = createMemoryRouter([{ path: "/tutorial", element: <Tutorial /> }, { path: "*", element: <p>another page</p> }], { initialEntries: [at] });
  const view = render(
    <I18nProvider>
      <I18nBridge>
        <RouterProvider router={router} />
      </I18nBridge>
    </I18nProvider>,
  );
  // The course is a promise that is already resolved: one turn of the loop draws it.
  await act(async () => undefined);
  return { router, view };
}

const here = (router: { state: { location: { pathname: string; search: string } } }) => router.state.location.pathname + router.state.location.search;
const stored = () => JSON.parse(localStorage.getItem(TUTORIAL_KEY) ?? "null") as { read: string[] } | null;

describe("the Tutorial page", () => {
  it("serves /tutorial", () => {
    expect(systemRoutes.map((route) => route.path)).toContain("/tutorial");
  });

  it("is in the System menu and opens /tutorial", async () => {
    const router = createMemoryRouter(
      [{ element: <Layout />, children: [{ path: "/", element: <div>home page</div> }, { path: "/tutorial", element: <Tutorial /> }] }],
      { initialEntries: ["/"] },
    );
    render(
      <I18nProvider>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /^System/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Tutorial/ }));
    expect(await screen.findByRole("heading", { level: 1, name: "Tutorial" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/tutorial");
  });

  it("opens lesson 1 from the bundle with no command and no request", async () => {
    await page();
    expect(screen.getByRole("heading", { level: 1, name: "Tutorial" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: `1. ${courseOf("en").lessons[0]!.title}` })).toBeInTheDocument();
    expect(screen.getByText("0 of 6 read · 0%", { exact: false })).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Search the tutorial" })).toBeInTheDocument();
    expect(runs).toEqual([]);
    expect(fetched).not.toHaveBeenCalled();
  });

  it("answers the course at once in both languages, the same lessons and the 66 terms", async () => {
    for (const lang of ["en", "vi"] as const) {
      const course = await tutorialApi.course(lang);
      expect(course.lessons.map((lesson) => lesson.id)).toEqual(LESSON_IDS);
      expect(course.glossary).toHaveLength(66);
    }
    expect(fetched).not.toHaveBeenCalled();
  });

  it("keeps a lesson marked as read under vt-tutorial, and again after the page opens again", async () => {
    const { view } = await page();
    fireEvent.click(screen.getByRole("button", { name: "Mark as read" }));
    expect(stored()).toEqual({ read: [LESSON_IDS[0]] });
    expect(screen.getByText("1 of 6 read · 17%", { exact: false })).toBeInTheDocument();
    view.unmount();
    await page();
    expect(screen.getByText("1 of 6 read · 17%", { exact: false })).toBeInTheDocument();
    expect(readProgress()).toEqual({ read: [LESSON_IDS[0]] });
  });

  it("reads the five steps the page had before, an unknown lesson and a broken text as nothing read", () => {
    localStorage.setItem(TUTORIAL_KEY, JSON.stringify({ done: ["download", "alpha"] }));
    expect(readProgress()).toEqual({ read: [] });
    localStorage.setItem(TUTORIAL_KEY, JSON.stringify({ read: ["no-such-lesson", LESSON_IDS[2], LESSON_IDS[0]] }));
    expect(readProgress()).toEqual({ read: [LESSON_IDS[0], LESSON_IDS[2]] });
    localStorage.setItem(TUTORIAL_KEY, "{not json");
    expect(readProgress()).toEqual({ read: [] });
  });

  it("works when the browser refuses its storage", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation((key) => {
      if (key === TUTORIAL_KEY) throw new Error("blocked");
      return null;
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation((key) => {
      if (key === TUTORIAL_KEY) throw new Error("blocked");
    });
    await page();
    fireEvent.click(screen.getByRole("button", { name: "Mark as read" }));
    expect(screen.getByText("1 of 6 read · 17%", { exact: false })).toBeInTheDocument();
  });

  it("keeps the place in the address: a lesson, the glossary with an open term, a search", async () => {
    const { router } = await page("en", `/tutorial?lesson=${LESSON_IDS[5]}`);
    expect(screen.getByRole("heading", { level: 2, name: new RegExp(`^6\\. `) })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search the tutorial" }), { target: { value: "drawdown" } });
    await act(async () => undefined);
    expect(here(router)).toBe(`/tutorial?lesson=${LESSON_IDS[5]}&q=drawdown`);
    expect(screen.getAllByText("Term").length).toBeGreaterThan(0);
    cleanup();
    await page("en", "/tutorial?lesson=glossary&term=sharpe-ratio");
    expect(screen.getAllByText("66 terms").length).toBeGreaterThan(0);
    const open = screen.getByRole("button", { name: /Sharpe ratio/, expanded: true });
    expect(open).toBeInTheDocument();
  });

  it("an address the course does not have opens lesson 1", async () => {
    await page("en", "/tutorial?lesson=nothing-here");
    expect(screen.getByRole("heading", { level: 2, name: /^1\. / })).toBeInTheDocument();
  });

  it("keeps what was read when the language changes", async () => {
    localStorage.setItem(TUTORIAL_KEY, JSON.stringify({ read: LESSON_IDS.slice(0, 5) }));
    const { view } = await page("en", `/tutorial?lesson=${LESSON_IDS[5]}`);
    expect(screen.getByText("5 of 6 read · 83%", { exact: false })).toBeInTheDocument();
    view.unmount();
    await page("vi", `/tutorial?lesson=${LESSON_IDS[5]}`);
    expect(screen.getByRole("heading", { level: 2, name: `6. ${courseOf("vi").lessons[5]!.title}` })).toBeInTheDocument();
  });
});

describe("words", () => {
  it("the page is in Vietnamese around the lesson's own Vietnamese text, and quant terms stay as they are", async () => {
    await page("vi");
    expect(screen.getByRole("heading", { level: 1, name: "Hướng dẫn" })).toBeInTheDocument();
    for (const level of ["Cơ bản", "Trung cấp", "Nâng cao"]) expect(screen.getAllByText(new RegExp(level)).length).toBeGreaterThan(0);
    expect(screen.getByRole("heading", { level: 2, name: `1. ${courseOf("vi").lessons[0]!.title}` })).toBeInTheDocument();
    cleanup();
    await page("vi", "/tutorial?lesson=glossary&term=sharpe-ratio");
    expect(screen.getByRole("button", { name: /Sharpe ratio/, expanded: true })).toBeInTheDocument();
  });

  it("every text of the page around the lessons has a Vietnamese entry", async () => {
    const seen = new Set<string>();
    const note = () => textsOf(document.body).forEach((text) => seen.add(text));
    // Lesson 1, read and not; the glossary with a term open; a search with hits and one with none; the last lesson.
    await page();
    note();
    fireEvent.click(screen.getByRole("button", { name: "Mark as read" }));
    note();
    cleanup();
    await page("en", "/tutorial?lesson=glossary&term=sharpe-ratio");
    note();
    cleanup();
    await page("en", "/tutorial?q=drawdown");
    note();
    cleanup();
    await page("en", "/tutorial?q=zzzz");
    note();
    cleanup();
    await page("en", `/tutorial?lesson=${LESSON_IDS[5]}`);
    note();
    // The lessons and the terms are the course's own text in each language, not the catalog's.
    const course = courseOf("en");
    const own = new Set<string>([
      ...course.lessons.flatMap((lesson) => [lesson.title, `${lesson.order}. ${lesson.title}`, lesson.summary]),
      ...course.glossary.flatMap((item) => [item.term, item.meaning]),
      ...Object.values(course.levels).map((level) => level.label),
      ...Object.values(course.topics).map((topic) => topic.label),
    ]);
    // A letter of the jump bar is a letter in both languages.
    const chrome = [...seen].filter((text) => !own.has(text) && !/^[A-Z#]$/.test(text) && !course.lessons.some((lesson) => text.includes(lesson.title)));
    const left = missing(chrome).filter((text) => !course.glossary.some((item) => text.startsWith(item.term) || item.meaning.startsWith(text)));
    expect(left).toEqual([]);
    expect(within(document.body).queryByText("Page not found")).toBeNull();
  });
});
