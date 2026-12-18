import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ErrorView } from "../../design/contract/common";
import type { TutorialCourse } from "./content/types";
import { LanguageProvider } from "../../i18n";
import { errorState, fullState, loadingState } from "../shared/state";
import { courseOf } from "./content";
import { TutorialView, type TutorialViewProps } from "./TutorialView";
import { shortTitle, type TutorialAddress } from "./tutorial";

// The Tutorial as a person uses it: the contents, a lesson, a word that opens its definition, the glossary, the search.

afterEach(cleanup);

const NO: TutorialAddress = { lesson: "", term: "", q: "" };
const course = courseOf("en");

function draw(extra: Partial<TutorialViewProps> = {}, lang: "en" | "vi" = "en") {
  const onAddress = vi.fn();
  const onRead = vi.fn();
  const onRetry = vi.fn();
  const props: TutorialViewProps = {
    state: fullState<TutorialCourse>(courseOf(lang), "2026-12-06T10:00:00Z"),
    address: NO,
    progress: { read: [] },
    onAddress,
    onRead,
    onRetry,
    ...extra,
  };
  const view = render(
    <LanguageProvider initial={lang}>
      <TutorialView {...props} />
    </LanguageProvider>,
  );
  return { onAddress, onRead, onRetry, ...view };
}

// The contents column and the rail show from a width the test page does not have, so they are found hidden.
const HIDDEN = { hidden: true } as const;
const contents = () => screen.getByRole("navigation", { name: "Tutorial contents", ...HIDDEN });

describe("the contents", () => {
  it("lists the six lessons in three levels and the glossary, with the open one marked", () => {
    draw();
    const nav = contents();
    for (const lesson of course.lessons) {
      expect(within(nav).getByRole("link", { name: new RegExp(shortTitle(lesson.title).slice(0, 20)), ...HIDDEN })).toBeInTheDocument();
    }
    expect(within(nav).getAllByRole("heading", { level: 2, ...HIDDEN }).map((heading) => heading.textContent)).toEqual(["Basic", "Intermediate", "Advanced", "Reference"]);
    expect(within(nav).getByRole("link", { name: /Glossary/, ...HIDDEN })).toHaveTextContent("66 terms");
    expect(within(nav).getAllByRole("link", HIDDEN).filter((link) => link.getAttribute("aria-current") === "page")).toHaveLength(1);
    expect(within(nav).getByRole("link", { name: /platform/, ...HIDDEN })).toHaveAttribute("aria-current", "page");
  });

  it("says how much is read, in words and in a bar, and ticks a read lesson in words too", () => {
    draw({ progress: { read: ["01-platform-architecture", "02-quant-foundations"] } });
    const nav = contents();
    expect(within(nav).getByText("2 of 6 read · 33%")).toBeInTheDocument();
    expect(within(nav).getByRole("progressbar", { name: "Lessons read", ...HIDDEN })).toHaveAttribute("value", "0.33");
    expect(within(nav).getAllByText(", read")).toHaveLength(2);
  });

  it("opens a lesson from its link, and leaves a modified click to the browser", () => {
    const { onAddress } = draw();
    const link = within(contents()).getByRole("link", { name: /Quant trading basics/, ...HIDDEN });
    expect(link).toHaveAttribute("href", "/tutorial?lesson=02-quant-foundations");
    fireEvent.click(link, { ctrlKey: true });
    expect(onAddress).not.toHaveBeenCalled();
    fireEvent.click(link);
    expect(onAddress).toHaveBeenCalledWith({ lesson: "02-quant-foundations" });
  });

  it("is one menu as well, for a narrow page", () => {
    draw();
    expect(screen.getByRole("button", { name: "Contents" })).toBeInTheDocument();
  });
});

describe("a lesson", () => {
  it("shows its header, its text, its headings in the rail and a Next lesson link", () => {
    const { onAddress } = draw();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Tutorial");
    expect(screen.getByRole("heading", { level: 2, name: /^1\. The platform/ })).toBeInTheDocument();
    const header = screen.getByRole("heading", { level: 2, name: /^1\. The platform/ }).closest("header") as HTMLElement;
    expect(within(header).getByText("Basic")).toBeInTheDocument();
    expect(within(header).getByText("12 min")).toBeInTheDocument();
    const rail = screen.getByRole("navigation", { name: "On this page", ...HIDDEN });
    expect(within(rail).getAllByRole("button", HIDDEN)).toHaveLength(5);
    expect(screen.getAllByRole("heading", { level: 3 }).length).toBeGreaterThanOrEqual(5);
    expect(screen.getAllByRole("figure").length).toBeGreaterThanOrEqual(3);
    expect(screen.getAllByRole("note").map((note) => note.getAttribute("aria-label"))).toEqual(["Note: Isolation and data safety", "Tip: The one-door rule (the CLI is the one interface)"]);
    const next = screen.getByRole("link", { name: /Next lesson/ });
    fireEvent.click(next);
    expect(onAddress).toHaveBeenCalledWith({ lesson: "02-quant-foundations", term: "" });
  });

  it("scrolls from the rail to a heading", () => {
    draw();
    const rail = screen.getByRole("navigation", { name: "On this page", ...HIDDEN });
    const target = document.getElementById("01-platform-architecture-h2");
    expect(target).not.toBeNull();
    const scroll = vi.fn();
    (target as HTMLElement).scrollIntoView = scroll;
    fireEvent.click(within(rail).getAllByRole("button", HIDDEN)[1] as HTMLElement);
    expect(scroll).toHaveBeenCalled();
    expect(target).toHaveFocus();
  });

  it("marks it read and unread, and says so in a badge", () => {
    const { onRead, rerender } = draw();
    fireEvent.click(screen.getByRole("button", { name: "Mark as read" }));
    expect(onRead).toHaveBeenCalledWith("01-platform-architecture", true);
    expect(screen.queryByText("Read")).toBeNull();
    rerender(
      <LanguageProvider initial="en">
        <TutorialView state={fullState(course, "x")} address={NO} progress={{ read: ["01-platform-architecture"] }} onAddress={vi.fn()} onRead={onRead} onRetry={vi.fn()} />
      </LanguageProvider>,
    );
    expect(screen.getByText("Read")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mark as read" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Mark as read" }));
    expect(onRead).toHaveBeenLastCalledWith("01-platform-architecture", false);
  });

  it("has no Next lesson at the last one", () => {
    draw({ address: { ...NO, lesson: "06-advanced-cli-bots-automation" } });
    expect(screen.queryByRole("link", { name: /Next lesson/ })).toBeNull();
    const header = screen.getByRole("heading", { level: 2, name: /^6\. / }).closest("header") as HTMLElement;
    expect(within(header).getByText("Advanced")).toBeInTheDocument();
    expect(within(header).getByText("22 min")).toBeInTheDocument();
  });

  it("says Not translated yet for a lesson the language misses", () => {
    const missing: TutorialCourse = { ...course, lang: "vi", untranslated: ["01-platform-architecture"] };
    draw({ state: fullState(missing, "x") });
    expect(screen.getByText("Not translated yet")).toBeInTheDocument();
  });
});

describe("a word that opens its definition", () => {
  it("opens a card with the definition, and the card goes with Escape, the focus back on the word", () => {
    draw();
    const word = screen.getAllByRole("button", { name: "alpha" })[0] as HTMLElement;
    expect(word).toHaveAttribute("aria-haspopup", "dialog");
    act(() => word.focus());
    fireEvent.click(word);
    const card = screen.getByRole("dialog", { name: "alpha" });
    expect(card).toHaveTextContent("forecasts excess return");
    expect(card).toHaveTextContent("@register_alpha");
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(word).toHaveFocus();
  });

  it("opens the glossary at the term from the card", () => {
    const { onAddress } = draw();
    fireEvent.click(screen.getAllByRole("button", { name: "alpha" })[0] as HTMLElement);
    fireEvent.click(within(screen.getByRole("dialog", { name: "alpha" })).getByRole("button", { name: "Open in the glossary" }));
    expect(onAddress).toHaveBeenCalledWith({ lesson: "glossary", term: "alpha" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("is drawn open when the address names the term", () => {
    draw({ address: { ...NO, lesson: "01-platform-architecture", term: "alpha" } });
    expect(screen.getByRole("dialog", { name: "alpha" })).toBeInTheDocument();
  });

  it("links a term once in a lesson", () => {
    draw();
    expect(screen.getAllByRole("button", { name: "alpha" })).toHaveLength(1);
  });

  it("is a link in the key terms to the glossary", () => {
    const { onAddress } = draw();
    fireEvent.click(screen.getByRole("button", { name: "Alpha" }));
    expect(onAddress).toHaveBeenCalledWith({ lesson: "glossary", term: "alpha" });
  });
});

describe("the glossary", () => {
  const glossary: TutorialAddress = { lesson: "glossary", term: "", q: "" };

  it("lists the 66 terms under their letters with a jump bar", () => {
    draw({ address: glossary });
    expect(screen.getAllByText("66 terms").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("heading", { level: 4 })).toHaveLength(66);
    const jump = screen.getByRole("navigation", { name: "Jump to a letter" });
    expect(within(jump).getAllByRole("button")).toHaveLength(26);
    expect(within(jump).getByRole("button", { name: "A" })).toBeEnabled();
    expect(within(jump).getByRole("button", { name: "Z" })).toBeDisabled();
    expect(screen.getByRole("heading", { level: 3, name: "A" })).toBeInTheDocument();
  });

  it("opens a term in place, with where it is used, and not as a dialog", () => {
    const { onAddress } = draw({ address: { ...glossary, term: "sharpe-ratio" } });
    const open = screen.getByRole("button", { name: /^Sharpe ratio/ });
    expect(open).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByRole("dialog")).toBeNull();
    const row = open.closest("[id='term-sharpe-ratio']") as HTMLElement;
    expect(row).toHaveTextContent("excess return per unit");
    expect(row).toHaveTextContent("Used in");
    const used = within(row).getAllByRole("button", { name: /^Lesson \d/ });
    expect(used.length).toBeGreaterThan(0);
    fireEvent.click(used[0] as HTMLElement);
    expect(onAddress).toHaveBeenCalledWith({ lesson: "02-quant-foundations", term: "sharpe-ratio" });
  });

  it("closes an open term and opens another", () => {
    const { onAddress } = draw({ address: { ...glossary, term: "sharpe-ratio" } });
    fireEvent.click(screen.getByRole("button", { name: /^Sharpe ratio/ }));
    expect(onAddress).toHaveBeenLastCalledWith({ lesson: "glossary", term: "", q: "" }, { replace: true });
    fireEvent.click(screen.getByRole("button", { name: /^alpha/ }));
    expect(onAddress).toHaveBeenLastCalledWith({ lesson: "glossary", term: "alpha", q: "" }, { replace: true });
  });

  it("is filtered by the search, with the matches marked, and says when none match", () => {
    draw({ address: { ...glossary, q: "drawdown" } });
    expect(screen.getByText(/^\d+ of 66 terms$/)).toBeInTheDocument();
    expect(document.querySelectorAll("mark").length).toBeGreaterThan(0);
    cleanup();
    draw({ address: { ...glossary, q: "zzzz" } });
    expect(screen.getByText("No term matches “zzzz”")).toBeInTheDocument();
  });
});

describe("the search", () => {
  it("lists terms and lessons with the matches marked, each a link", () => {
    const { onAddress } = draw({ address: { ...NO, q: "drawdown" } });
    expect(screen.getByText(/^\d+ results$/)).toBeInTheDocument();
    const results = screen.getByRole("list", { name: "Search results" });
    expect(within(results).getAllByRole("listitem").length).toBeLessThanOrEqual(50);
    expect(results.querySelectorAll("mark").length).toBeGreaterThan(3);
    const link = within(results).getAllByRole("link")[0] as HTMLElement;
    fireEvent.click(link);
    expect(onAddress).toHaveBeenCalledWith(expect.objectContaining({ lesson: "glossary" }));
  });

  it("says when nothing matches, and clears", () => {
    const { onAddress } = draw({ address: { ...NO, q: "zzzz" } });
    expect(screen.getByText("No results for “zzzz”")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(onAddress).toHaveBeenCalledWith({ q: "" }, { replace: true });
  });

  it("is typed in the field of the page, and the key / goes to it", () => {
    const { onAddress } = draw();
    const field = screen.getByRole("searchbox", { name: "Search the tutorial" });
    expect(field).toHaveAttribute("aria-keyshortcuts", "/");
    fireEvent.keyDown(document.body, { key: "/" });
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: "slippage" } });
    expect(onAddress).toHaveBeenCalledWith({ ...NO, q: "slippage" }, { replace: true });
  });

  it("leaves the key / to a field that is being typed in", () => {
    draw({ address: { ...NO, q: "bar" } });
    const field = screen.getByRole("searchbox", { name: "Search the tutorial" });
    act(() => field.blur());
    const other = document.createElement("input");
    document.body.appendChild(other);
    other.focus();
    fireEvent.keyDown(other, { key: "/" });
    expect(other).toHaveFocus();
    other.remove();
  });

  it("empties the field on Escape", () => {
    const { onAddress } = draw({ address: { ...NO, q: "bar" } });
    fireEvent.keyDown(screen.getByRole("searchbox", { name: "Search the tutorial" }), { key: "Escape" });
    expect(onAddress).toHaveBeenCalledWith({ ...NO, q: "" }, { replace: true });
  });
});

describe("the states of the page", () => {
  it("loads: a skeleton, no search field", () => {
    draw({ state: loadingState<TutorialCourse>() });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Tutorial");
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Tutorial contents" })).toBeNull();
  });

  it("says Still working when it is slow", () => {
    draw({ state: loadingState<TutorialCourse>(true) });
    expect(screen.getByText(/Still working/)).toBeInTheDocument();
  });

  it("fails with the message and a Try again", () => {
    const error: ErrorView = { code: "NETWORK", message: "Cannot reach the server.", problems: [], retryable: true, command: null };
    const { onRetry } = draw({ state: errorState<TutorialCourse>(error) });
    expect(screen.getByText("The lesson did not load")).toBeInTheDocument();
    expect(screen.getByText("Cannot reach the server.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalled();
  });
});

describe("in Vietnamese", () => {
  it("reads the Vietnamese lesson and its contents, with the quant terms in the original", () => {
    draw({}, "vi");
    const nav = screen.getByRole("navigation", { name: "Mục lục hướng dẫn", ...HIDDEN });
    expect(within(nav).getAllByRole("heading", { level: 2, ...HIDDEN }).map((heading) => heading.textContent)).toEqual(["Cơ bản", "Trung cấp", "Nâng cao", "Tra cứu"]);
    expect(screen.getByRole("heading", { level: 2, name: /^1\. Kiến trúc nền tảng/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Đánh dấu đã đọc" })).toBeInTheDocument();
    expect(screen.getAllByText("12 phút").length).toBeGreaterThan(0);
    expect(within(nav).getByRole("link", { name: /Bảng thuật ngữ/, ...HIDDEN })).toHaveTextContent("66 thuật ngữ");
  });

  it("leaves the lesson's own text alone, and does not translate it twice", () => {
    draw({}, "vi");
    expect(screen.getAllByText(/Rust/).length).toBeGreaterThan(0);
  });
});
