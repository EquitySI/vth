import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MarkdownReply, type ReplyPicture } from "./markdownreply";
import { COLLAPSED_ROWS, figureOf, sortRows } from "./markdowntable";

afterEach(cleanup);

const rows = (count: number) => Array.from({ length: count }, (_, at) => `| ${at + 1} | name_${String(at + 1).padStart(2, "0")} | ${(at * 7) % 10}.5 % |`);
const table = (count: number) => ["| Rank | Name | Return |", "|---|---|---|", ...rows(count)].join("\n");
const bodyRows = () => screen.getAllByRole("row").slice(1);

describe("a table in a reply", () => {
  it("shows 8 rows of a larger one, says how many there are and opens with Show all", () => {
    render(<MarkdownReply text={table(40)} />);
    expect(bodyRows()).toHaveLength(COLLAPSED_ROWS);
    expect(screen.getByText("First 8 of 40 rows")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show all 40 rows" }));
    expect(bodyRows()).toHaveLength(40);
    expect(screen.getByRole("button", { name: "Show first 8 rows" })).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByRole("button", { name: "Show first 8 rows" }));
    expect(bodyRows()).toHaveLength(8);
  });

  it("does not collapse a table of 8 rows or fewer", () => {
    render(<MarkdownReply text={table(8)} />);
    expect(bodyRows()).toHaveLength(8);
    expect(screen.queryByRole("button", { name: /Show all/ })).toBeNull();
  });

  it("scrolls inside its own box and the box takes the focus", () => {
    render(<MarkdownReply text={table(3)} />);
    expect(screen.getByRole("group", { name: "Table: Rank, Name, Return" })).toHaveAttribute("tabindex", "0");
  });

  it("sorts by a header: ascending, descending, then as written, and says so in aria-sort", () => {
    render(<MarkdownReply text={table(5)} />);
    const header = screen.getByRole("columnheader", { name: /Return/ });
    expect(header).toHaveAttribute("aria-sort", "none");
    const names = () => bodyRows().map((row) => within(row).getAllByRole("cell")[1]?.textContent);
    expect(names()).toEqual(["name_01", "name_02", "name_03", "name_04", "name_05"]);
    fireEvent.click(screen.getByRole("button", { name: "Return" }));
    expect(header).toHaveAttribute("aria-sort", "ascending");
    expect(names()).toEqual(["name_01", "name_04", "name_03", "name_02", "name_05"]);
    fireEvent.click(screen.getByRole("button", { name: "Return" }));
    expect(header).toHaveAttribute("aria-sort", "descending");
    expect(names()[0]).toBe("name_05");
    fireEvent.click(screen.getByRole("button", { name: "Return" }));
    expect(header).toHaveAttribute("aria-sort", "none");
    expect(names()).toEqual(["name_01", "name_02", "name_03", "name_04", "name_05"]);
  });

  it("sorts the whole table, not only the rows shown", () => {
    render(<MarkdownReply text={table(40)} />);
    fireEvent.click(screen.getByRole("button", { name: "Rank" }));
    fireEvent.click(screen.getByRole("button", { name: "Rank" }));
    expect(within(bodyRows()[0] as HTMLElement).getAllByRole("cell")[0]?.textContent).toBe("40");
  });

  it("reads the figure in a cell", () => {
    expect(figureOf("+12.4 %")).toBe(12.4);
    expect(figureOf("-1,200")).toBe(-1200);
    expect(figureOf("−2.5")).toBe(-2.5);
    expect(figureOf("n/a")).toBeNull();
    expect(sortRows(["b", "10", "9"], (x) => x, false, "ascending")).toEqual(["9", "10", "b"]);
    expect(sortRows(["x", "3", "1"], (x) => x, true, "ascending")).toEqual(["1", "3", "x"]);
  });
});

const PICTURE: ReplyPicture = { id: "plot", src: "/mock/plot.svg", width: 640, height: 360 };
const IMAGE = '![Drawdown of mom_demo](img:plot "Drawdown, January to April")';

describe("a picture in a reply", () => {
  it("is a shimmer box of the picture's ratio, with its caption, until it loads", () => {
    render(<MarkdownReply text={IMAGE} pictures={[PICTURE]} />);
    const open = screen.getByRole("button", { name: "Open picture: Drawdown of mom_demo" });
    expect(open).toBeDisabled();
    expect(open).toHaveStyle({ aspectRatio: "640 / 360" });
    expect(screen.getByRole("status", { name: "Loading the picture" })).toBeInTheDocument();
    expect(screen.getByText("Drawdown, January to April")).toBeInTheDocument();
    expect(screen.getByAltText("Drawdown of mom_demo")).toHaveAttribute("src", "/mock/plot.svg");
  });

  it("opens in a viewer once loaded and closes on Escape and on Close", () => {
    render(<MarkdownReply text={IMAGE} pictures={[PICTURE]} />);
    fireEvent.load(screen.getByAltText("Drawdown of mom_demo"));
    const open = screen.getByRole("button", { name: "Open picture: Drawdown of mom_demo" });
    expect(open).toBeEnabled();
    expect(screen.queryByRole("status", { name: "Loading the picture" })).toBeNull();

    fireEvent.click(open);
    expect(screen.getByRole("dialog", { name: "Picture" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();

    fireEvent.click(open);
    fireEvent.click(screen.getAllByRole("button", { name: "Close" })[0] as HTMLElement);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says Image could not load, with the alt text and Retry, and tries again", () => {
    render(<MarkdownReply text={IMAGE} pictures={[PICTURE]} />);
    fireEvent.error(screen.getByAltText("Drawdown of mom_demo"));
    const note = screen.getByRole("group", { name: /Image could not load/ });
    expect(within(note).getByText("Image could not load")).toBeInTheDocument();
    expect(within(note).getByText("Drawdown of mom_demo")).toBeInTheDocument();
    fireEvent.click(within(note).getByRole("button", { name: /Retry/ }));
    expect(screen.getByAltText("Drawdown of mom_demo")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /Image could not load/ })).toBeNull();
  });

  it("draws a picture the reply does not list as one that could not load", () => {
    render(<MarkdownReply text="![A remote picture](img:unknown)" pictures={[PICTURE]} />);
    expect(screen.getByText("Image could not load")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });

  it("never draws a picture from an address", () => {
    render(<MarkdownReply text="![x](https://example.com/a.png)" pictures={[PICTURE]} />);
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText("![x](https://example.com/a.png)")).toBeInTheDocument();
  });
});

describe("a chart in a reply", () => {
  const spec = { type: "line", title: "Equity of the top 2", format: "percent", start: "2026-01-01", stepDays: 1, series: [{ name: "rev_demo", values: [0, 1, 2, 3] }, { name: "mom_demo", values: [0, 2, 1, 4] }] };
  const text = `\`\`\`chart\n${JSON.stringify(spec)}\n\`\`\``;

  it("is drawn by the view chart, which reads a value by keyboard", () => {
    render(<MarkdownReply text={text} />);
    const chart = screen.getByRole("group", { name: "Equity of the top 2" });
    expect(within(chart).getByRole("button", { name: "Chart" })).toHaveAttribute("aria-pressed", "true");
    expect(within(chart).getAllByText(/rev_demo/).length).toBeGreaterThan(0);
  });

  it("has a table of the same figures as its fallback", () => {
    render(<MarkdownReply text={text} />);
    fireEvent.click(screen.getByRole("button", { name: "Table" }));
    const grid = screen.getByRole("table");
    expect(within(grid).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Date", "rev_demo", "mom_demo"]);
    expect(within(grid).getAllByRole("row")).toHaveLength(5);
    expect(within(grid).getByText("2026-01-04")).toBeInTheDocument();
    const last = within(grid).getAllByRole("row")[4] as HTMLElement;
    expect(within(last).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["2026-01-04", "3.0\u00a0%", "4.0\u00a0%"]);
  });
});

describe("a link in a reply", () => {
  it("goes through the router with a plain press, and keeps the browser's own with a modifier", () => {
    const open = vi.fn();
    render(<MarkdownReply text="See [rev_demo](/research/alphas/rev_demo)." onOpen={open} />);
    const link = screen.getByRole("link", { name: "rev_demo" });
    expect(link).toHaveAttribute("href", "/research/alphas/rev_demo");
    fireEvent.click(link, { ctrlKey: true });
    expect(open).not.toHaveBeenCalled();
    fireEvent.click(link);
    expect(open).toHaveBeenCalledWith("/research/alphas/rev_demo");
  });

  it("says where it goes: the address is its description", () => {
    render(<MarkdownReply text="[r_5a0b9c12](/research/runs/r_5a0b9c12)" onOpen={vi.fn()} />);
    expect(screen.getByRole("link", { name: "r_5a0b9c12" })).toHaveAccessibleDescription("/research/runs/r_5a0b9c12");
  });

  it("is only text, with its address shown, when it is external or names no page", () => {
    render(<MarkdownReply text={"[docs](https://example.com/docs) and [x](/nowhere/x) and [y](javascript:alert(1))"} onOpen={vi.fn()} />);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText(/\[docs\]\(https:\/\/example\.com\/docs\)/)).toBeInTheDocument();
  });

  it("collapses a long group of links behind +N more", () => {
    const names = ["a_demo", "b_demo", "c_demo", "d_demo", "e_demo", "f_demo"];
    render(<MarkdownReply text={`Open: ${names.map((name) => `[${name}](/research/alphas/${name})`).join(" · ")}`} onOpen={vi.fn()} />);
    expect(screen.getAllByRole("link")).toHaveLength(4);
    fireEvent.click(screen.getByRole("button", { name: "+2 more" }));
    expect(screen.getAllByRole("link")).toHaveLength(6);
    expect(screen.getByRole("button", { name: "Show fewer" })).toHaveAttribute("aria-expanded", "true");
  });
});

describe("the rest of a reply", () => {
  it("sizes headings for a message and keeps a heading level under the page's", () => {
    render(<MarkdownReply text={"# Big\n## Middle\n### Small"} />);
    expect(screen.getAllByRole("heading").map((heading) => heading.getAttribute("aria-level"))).toEqual(["3", "4", "5"]);
  });

  it("draws fenced code with its language and a Copy button", () => {
    render(<MarkdownReply text={"```sql\nselect 1\n```"} />);
    expect(screen.getByText("sql")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy code" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Code, sql" })).toHaveAttribute("tabindex", "0");
  });

  it("draws a quote, and raw HTML as text", () => {
    const { container } = render(<MarkdownReply text={"> note\n\n<script>alert(1)</script>"} />);
    expect(container.querySelector("blockquote")).toHaveTextContent("note");
    expect(container.querySelector("script")).toBeNull();
    expect(screen.getByText("<script>alert(1)</script>")).toBeInTheDocument();
  });
});
