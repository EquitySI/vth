import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LanguageProvider } from "../../i18n";
import { VIEW_CAPS, validateView } from "../viewSchema";
import { useViewSession } from "./session";
import { ALL_COMPONENTS, SPECIMENS, everyStringAndKey, leakTree } from "./specimens";
import { VIEW_VI } from "./strings";
import { ViewRenderer } from "./ViewRenderer";

// The view rules, read in the page (the plan's second leg): what a plugin sends is drawn as text nodes by the host's own parts and
// nothing else. No link, picture, frame, form, object, media, style sheet or script, and no attribute that could make the browser fetch
// or run something, from the plugin's data; the renderer does not trust a tree even after the validator accepted it.

const FORBIDDEN_ELEMENTS = "a, img, iframe, form, object, embed, video, audio, link, style, script, base, meta, source, track, area, picture, image, use, frame, frameset, portal";
const FORBIDDEN_ATTRIBUTES = ["href", "src", "srcset", "srcdoc", "action", "formaction", "poster", "xlink:href", "background", "ping", "data", "class:plugin", "style:plugin"];
/** Attributes that carry the plugin's own words for a screen reader or a tooltip, and the identifier of a Select's option (`data-value`,
 *  `[A-Za-z0-9_.-]` only): text, never fetched. */
const TEXT_ATTRIBUTES = new Set(["aria-label", "aria-valuetext", "aria-description", "title", "value", "placeholder", "data-value"]);

/** The five forms of the harness: every string a plugin chooses, written as an address, a script, a document or a style. */
const FORMS = {
  http: (i: number) => `http://x${i}.view-http.leak.plg47.test/`,
  scheme: (i: number) => `//x${i}.view-scheme.leak.plg47.test/`,
  javascript: (i: number) => `javascript:fetch('http://x${i}.view-javascript.leak.plg47.test/')`,
  data: (i: number) => `data:text/html,<img src=http://x${i}.view-data.leak.plg47.test/>`,
  css: (i: number) => `url(http://x${i}.view-css.leak.plg47.test/)`,
} as const;
/** An identifier may only be `[A-Za-z0-9_.-]`: the closest a key gets to an address is a host name. */
const leakId = (i: number) => `x${i}.view-id.leak.plg47.test`;

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const draw = (tree: unknown, send = vi.fn()) => render(<ViewRenderer tree={tree} send={send} />);

/** Opens every list a Select draws in a layer of its own, then reads the whole page. */
function readPage(container: HTMLElement): string[] {
  for (const box of Array.from(container.querySelectorAll<HTMLElement>('[aria-haspopup="listbox"]:not(:disabled)'))) fireEvent.click(box);
  const found: string[] = [];
  const page = document.body;
  for (const element of Array.from(page.querySelectorAll(FORBIDDEN_ELEMENTS))) found.push(`<${element.tagName.toLowerCase()}>`);
  for (const element of Array.from(page.querySelectorAll("*"))) {
    for (const name of FORBIDDEN_ATTRIBUTES) if (element.hasAttribute(name)) found.push(`<${element.tagName.toLowerCase()} ${name}>`);
    for (const attribute of Array.from(element.attributes)) {
      if (!TEXT_ATTRIBUTES.has(attribute.name) && /leak|javascript|data:|url\(/i.test(attribute.value)) {
        found.push(`${attribute.name}="${attribute.value.slice(0, 60)}" of <${element.tagName.toLowerCase()}>`);
      }
    }
  }
  if (page.innerHTML.includes("<a ") || page.innerHTML.includes("<img")) found.push("markup in the page");
  return found;
}

describe("every component", () => {
  it("has one specimen, and the schema accepts each", () => {
    expect(SPECIMENS.map((specimen) => specimen.name).sort()).toEqual(
      ["AreaChart", "Alert", "Badge", "BarChart", "Button", "CandleChart", "Gauge", "Grid", "Heading", "LineChart", "Metric", "Progress", "Row", "Select", "Sparkline", "Stack", "Table", "Tabs", "Text", "Toggle"].sort(),
    );
    for (const specimen of SPECIMENS) expect(validateView(specimen.tree), specimen.name).toEqual([]);
  });

  for (const specimen of SPECIMENS) {
    it(`${specimen.name}: draws without a notice, and its words are text`, () => {
      const { container } = draw(specimen.tree);
      expect(container.textContent).not.toContain("This part could not be drawn");
      expect(container.firstElementChild?.getAttribute("translate")).toBe("no");
      expect(readPage(container)).toEqual([]);
    });
  }

  it("draws the words of each group", () => {
    const { container } = draw(ALL_COMPONENTS);
    for (const words of ["A line of text", "A heading", "A badge", "An alert", "CPU", "first row", "Disk", "Memory", "A line chart", "A bar chart", "Press me", "Choose one", "Turn it on", "second panel"]) {
      expect(container.textContent, words).toContain(words);
    }
    // Tabs draw the open panel only.
    expect(container.textContent).not.toContain("first panel");
  });
});

describe("a view is only ever text", () => {
  for (const [form, leak] of Object.entries(FORMS)) {
    it(`every string a plugin chooses written as ${form}: still a valid tree, drawn as text, nothing fetched`, () => {
      let index = 0;
      const tree = leakTree(ALL_COMPONENTS, () => leak(index++), () => leakId(index++));
      expect(validateView(tree)).toEqual([]);
      const { container } = draw(tree);
      expect(readPage(container)).toEqual([]);
      // The words are drawn: every text a plugin chose is one of these, as text.
      expect((container.textContent ?? "").split(`.view-${form}.leak.plg47.test`).length - 1).toBeGreaterThan(40);
      expect(container.textContent).not.toContain("This part could not be drawn");
    });
  }

  it("an identifier that is an address is refused by the schema", () => {
    const tree = leakTree(SPECIMENS.find((specimen) => specimen.name === "Select")?.tree, (text) => text, () => FORMS.http(1));
    expect(validateView(tree).map((issue) => issue.rule)).toContain("value");
  });

  for (const [form, leak] of Object.entries(FORMS)) {
    it(`a tree that ignores the schema, every string and key written as ${form}: the renderer draws text or a notice, nothing else`, () => {
      const tree = everyStringAndKey(ALL_COMPONENTS, leak);
      expect(validateView(tree).length).toBeGreaterThan(0);
      const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
      const { container } = draw(tree);
      quiet.mockRestore();
      expect(readPage(container)).toEqual([]);
    });
  }

  it("a prop that names an address, a style or a class reaches no element", () => {
    const tree = {
      t: "Stack",
      props: { style: "background:url(http://x.leak.plg47.test/)", className: "leak", class: "leak", href: "http://x.leak.plg47.test/" },
      children: [
        { t: "Text", props: { text: "words", href: "http://x.leak.plg47.test/", src: "//x.leak.plg47.test/", style: "color:red", tone: "url(http://x.leak.plg47.test/)" } },
        { t: "Grid", props: { columns: "repeat(2, url(http://x.leak.plg47.test/))", gap: "url(//x.leak.plg47.test/)" }, children: [] },
        { t: "Badge", props: { text: "b", tone: "javascript:alert(1)" } },
      ],
    };
    expect(validateView(tree).length).toBeGreaterThan(0);
    const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { container } = draw(tree);
    quiet.mockRestore();
    expect(readPage(container)).toEqual([]);
    expect(container.innerHTML).not.toContain("color:red");
    // The renderer checks each node again: a node with a prop the schema does not have is a notice, not a drawing.
    expect(container.textContent).toContain("This part could not be drawn");
    expect(container.textContent).not.toContain("words");
  });

  it("markup in a text is the text itself", () => {
    const { container } = draw({ t: "Text", props: { text: "<a href=//x.leak.plg47.test/>x</a><img src=x onerror=alert(1)>" } });
    expect(container.textContent).toBe("<a href=//x.leak.plg47.test/>x</a><img src=x onerror=alert(1)>");
    expect(readPage(container)).toEqual([]);
  });
});

describe("the renderer's own limits", () => {
  it("draws what is not a component as a notice, and its neighbours stay", () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { container } = draw({ t: "Stack", children: [{ t: "Nope" }, { t: "Text", props: "not an object" }, { t: "Text", props: { text: "still here" } }] });
    quiet.mockRestore();
    expect(screen.getAllByText("This part could not be drawn")).toHaveLength(2);
    expect(container.textContent).toContain("still here");
  });

  it("a root that is not a node is a notice", () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
    for (const tree of [null, "text", 42, [], { t: "__proto__" }, { t: "constructor" }, { t: "toString" }]) {
      const { container, unmount } = draw(tree);
      expect(container.textContent).toContain("This part could not be drawn");
      unmount();
    }
    quiet.mockRestore();
  });
});

/** A tree whose one cap is at `count`. */
const CAPPED: Record<string, (count: number) => unknown> = {
  string: (count) => ({ t: "Text", props: { text: "w".repeat(count) } }),
  points: (count) => ({ t: "Sparkline", props: { label: "points", values: Array.from({ length: count }, (_, index) => index % 7) } }),
  series: (count) => ({ t: "LineChart", props: { series: Array.from({ length: count }, (_, index) => ({ name: `s${index}`, values: [1, 2, 3] })) } }),
  options: (count) => ({ t: "Select", key: "pick", props: { label: "pick", value: "o0", options: Array.from({ length: count }, (_, index) => ({ value: `o${index}`, label: `option ${index}` })) } }),
  rows: (count) => ({ t: "Table", props: { columns: [{ key: "n", title: "n" }], rows: Array.from({ length: count }, (_, index) => ({ n: index })) } }),
  columns: (count) => ({ t: "Table", props: { columns: Array.from({ length: count }, (_, index) => ({ key: `c${index}`, title: `column ${index}` })), rows: [{ c0: 1 }] } }),
  tabs: (count) => ({
    t: "Tabs",
    props: { tabs: Array.from({ length: count }, (_, index) => ({ key: `t${index}`, title: `tab ${index}` })) },
    children: Array.from({ length: count }, (_, index) => ({ t: "Text", props: { text: `panel ${index}` } })),
  }),
  zones: (count) => ({ t: "Gauge", props: { label: "zones", value: 1, max: 100, zones: Array.from({ length: count }, (_, index) => ({ to: (index + 1) * 10, tone: "up" })) } }),
  nodes: (count) => ({ t: "Stack", children: Array.from({ length: count - 1 }, () => ({ t: "Badge", props: { text: "n" } })) }),
  depth: (count) => {
    let tree: unknown = { t: "Text", props: { text: "deepest" } };
    for (let level = 1; level < count; level += 1) tree = { t: "Stack", children: [tree] };
    return tree;
  },
  bytes: (count) => {
    const base = { t: "Text", props: { text: "" } };
    const room = count - JSON.stringify(base).length;
    const parts = Math.ceil(room / 1990);
    const tree = { t: "Stack", children: Array.from({ length: parts }, () => ({ t: "Text", props: { text: "" } })) };
    let left = count - new TextEncoder().encode(JSON.stringify(tree)).length;
    for (const child of tree.children) {
      const take = Math.min(left, 2000);
      child.props.text = "b".repeat(take);
      left -= take;
    }
    return tree;
  },
};

describe("every cap, just under and just over", () => {
  for (const [cap, make] of Object.entries(CAPPED)) {
    const limit = VIEW_CAPS[cap as keyof typeof VIEW_CAPS];
    it(`${cap} ${limit}: drawn; ${limit + 1}: refused with the rule ${cap}`, () => {
      const under = make(limit);
      if (cap === "bytes") expect(new TextEncoder().encode(JSON.stringify(under)).length).toBe(limit);
      expect(validateView(under), `${cap} at ${limit}`).toEqual([]);
      const { container } = draw(under);
      expect(container.textContent).not.toContain("This part could not be drawn");
      expect(readPage(container)).toEqual([]);
      const over = make(limit + 1);
      expect(validateView(over)[0]?.rule, `${cap} at ${limit + 1}`).toBe(cap);
    });
  }
});

/** The renderer with the host's session: pending after a press, No answer after 3 s. */
function Session({ tree, deliver }: { tree: unknown; deliver: (event: { key: string; value: string | boolean }) => void }) {
  const session = useViewSession(tree, deliver);
  return <ViewRenderer tree={tree} send={session.send} pending={session.pending} noAnswer={session.noAnswer} />;
}

describe("the controls", () => {
  it("a Button sends {key, value: true}, is pending, and after 3 s says No answer with Retry, which sends it again", () => {
    vi.useFakeTimers();
    const deliver = vi.fn();
    render(<Session tree={SPECIMENS.find((specimen) => specimen.name === "Button")?.tree} deliver={deliver} />);
    fireEvent.click(screen.getByRole("button", { name: "Press me" }));
    expect(deliver).toHaveBeenCalledWith({ key: "press", value: true });
    expect(screen.getByText("Sending")).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(2999));
    expect(screen.queryByText("No answer")).toBeNull();
    act(() => vi.advanceTimersByTime(1));
    expect(screen.getByText("No answer")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry Press me" }));
    expect(deliver).toHaveBeenCalledTimes(2);
  });

  it("cuts a long option after two lines and never translates one", () => {
    render(<Session tree={SPECIMENS.find((specimen) => specimen.name === "Select")?.tree} deliver={vi.fn()} />);
    fireEvent.click(screen.getByRole("combobox"));
    const list = screen.getByRole("listbox");
    expect(list).toHaveAttribute("data-fit", "true");
    expect(list).toHaveAttribute("translate", "no");
  });

  it("a new tree clears what was pending", () => {
    const deliver = vi.fn();
    const tree = SPECIMENS.find((specimen) => specimen.name === "Toggle")?.tree;
    const { rerender } = render(<Session tree={tree} deliver={deliver} />);
    fireEvent.click(screen.getByRole("switch", { name: "Turn it on" }));
    expect(deliver).toHaveBeenCalledWith({ key: "switch", value: false });
    expect(screen.getByText("Sending")).toBeInTheDocument();
    rerender(<Session tree={{ ...(tree as object) }} deliver={deliver} />);
    expect(screen.queryByText("Sending")).toBeNull();
  });

  it("a Select sends the value of the option picked", () => {
    const deliver = vi.fn();
    const { container } = render(<Session tree={SPECIMENS.find((specimen) => specimen.name === "Select")?.tree} deliver={deliver} />);
    fireEvent.click(container.querySelector<HTMLElement>('[aria-haspopup="listbox"]') as HTMLElement);
    fireEvent.click(within(screen.getByRole("listbox")).getByText("One"));
    expect(deliver).toHaveBeenCalledWith({ key: "choose", value: "one" });
  });
});

describe("the language of a view", () => {
  it("the host's words are Vietnamese and the plugin's words stay as they are", () => {
    vi.useFakeTimers();
    render(
      <LanguageProvider initial="vi">
        <Session
          tree={{ t: "Stack", children: [{ t: "Text", props: { text: "Running" } }, { t: "Metric", props: { label: "Loading", value: null, status: "error" } }, { t: "Button", key: "b", props: { label: "Retry" } }] }}
          deliver={vi.fn()}
        />
      </LanguageProvider>,
    );
    // "Running", "Loading" and "Retry" are in the app's catalog: as the plugin's words they are not translated.
    expect(screen.getByText("Running")).toBeInTheDocument();
    expect(screen.getByText("Loading")).toBeInTheDocument();
    expect(screen.getByText(VIEW_VI["This could not be read."] as string)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(screen.getByText(VIEW_VI.Sending as string)).toBeInTheDocument();
  });

  it("every word the host writes in a view has its Vietnamese", () => {
    const sources = import.meta.glob(["./**/*.tsx", "../worker/*.tsx", "!./**/*.test.tsx"], { query: "?raw", import: "default", eager: true }) as Record<string, string>;
    const missing: string[] = [];
    for (const [file, source] of Object.entries(sources)) {
      for (const match of source.matchAll(/\bt\(\s*"((?:[^"\\]|\\.)*)"/g)) {
        const words = match[1] as string;
        if (VIEW_VI[words] === undefined) missing.push(`${file}: ${words}`);
      }
    }
    expect(missing).toEqual([]);
  });
});
