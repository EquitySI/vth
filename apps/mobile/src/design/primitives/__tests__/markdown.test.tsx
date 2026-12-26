import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { ErrorRow } from "../errorrow";
import { cellText, figureOf, sortRows } from "../markdowntable";
import { chartRows } from "../chartblock";
import { MarkdownReply, type MarkdownReplyProps } from "../markdownreply";
import { OutputMessage } from "../message";
import type { ChartSpec } from "../richparse";
import { RichText } from "../richtext";
import { ToolCall } from "../toolcall";
import { noop, renderIn, wrap } from "./harness";

// The states of a reply in Markdown (design/screens: `chat-markdown`), then what a long, broken or hostile answer does.

const draw = (text: string, props: Partial<MarkdownReplyProps> = {}, locale: "en" | "vi" = "en") => renderIn(<MarkdownReply text={text} {...props} />, "light", locale);
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const rows = () => screen.getAllByTestId("table-row");

afterEach(cleanup);

const CHART = { type: "line", title: "Return of the top 2", format: "percent", start: "2026-09-15", stepDays: 1, series: [{ name: "rev_demo", values: [0, 1.25, -2] }, { name: "mom_demo", values: [0, 3] }] };
const RANK = [
  "rev_demo leads by Sharpe (2.10).",
  "### Ranking",
  "| Rank | Alpha | Return |\n|---|---|---|\n| 1 | [rev_demo](/research/alphas/rev_demo) | +12.4 % |\n| 2 | [mom_demo](/research/alphas/mom_demo) | -1.5 % |",
  `\`\`\`chart\n${JSON.stringify(CHART)}\n\`\`\``,
  "Open: [rev_demo](/research/alphas/rev_demo) · [mom_demo](/research/alphas/mom_demo)",
];
const MONTHS = Array.from({ length: 24 }, (_, at) => `| 2023-${String(at + 1).padStart(2, "0")} | ${40_000 + ((at * 7) % 24)} |`);
const QUERY = ["### Query", "```sql\nselect 1\n```", `| Month | Bars |\n|---|---|\n${MONTHS.join("\n")}`, "> Bars are counted in UTC.", "24 months. **2023-01** is the shortest.", "[Open in Data](/research/datasets/x?view=sql)"].join("\n\n");
const PLOT = "mom_demo falls 31.7 %:\n\n![Drawdown of mom_demo](img:drawdown \"Drawdown, January to April\")\n\n- The selloff takes 17.1 %.\n- The curve is flat.";

describe("the states of a reply", () => {
  it("chat-markdown ready", async () => {
    await draw([...RANK, QUERY, PLOT].join("\n\n"));
    expect(screen.getByRole("header", { name: "Ranking" })).toBeTruthy();
    expect(screen.getAllByText("Open it on the PC")).toHaveLength(2);
    expect(screen.getByText("Bars are counted in UTC.")).toBeTruthy();
    expect(screen.getAllByText("•")).toHaveLength(2);
  });

  it("chat-markdown ready in Vietnamese", async () => {
    await draw([...RANK, QUERY, PLOT].join("\n\n"), {}, "vi");
    expect(screen.getAllByText("Hãy mở trên PC")).toHaveLength(2);
    expect(button("Sao chép mã")).toBeTruthy();
    expect(button("Hiện cả 24 dòng")).toBeTruthy();
    // The words of the reply stay as the agent wrote them.
    expect(screen.getByRole("header", { name: "Ranking" })).toBeTruthy();
    expect(screen.getByText("Alpha")).toBeTruthy();
  });

  it.each(["loading", "image-failed", "image-viewer", "plot"])("chat-markdown %s", async () => {
    // The phone never loads a picture, so all of them are one note: what it shows and where it is.
    await draw(PLOT);
    expect(screen.getByLabelText("Picture: Drawdown of mom_demo")).toBeTruthy();
    expect(screen.getByText("Open it on the PC")).toBeTruthy();
    expect(screen.getByText("Drawdown, January to April")).toBeTruthy();
    expect(screen.queryByRole("image")).toBeNull();
  });

  it("chat-markdown error", async () => {
    await renderIn(<ErrorRow reason="The plot skill failed." onRetry={noop} />);
    expect(screen.getByText("The plot skill failed.")).toBeTruthy();
    expect(button("Retry")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Switch harness" })).toBeNull();
  });

  it("chat-markdown slow", async () => {
    await renderIn(<ToolCall kind="mcp" title="Used a tool" status="running" output="" />);
    expect(button("Used a tool Running").props.accessibilityState).toMatchObject({ busy: true });
  });

  it("chat-markdown large", async () => {
    const days = Array.from({ length: 500 }, (_, at) => `| day ${at} | ${at} |`);
    await draw(`| Day | Bars |\n|---|---|\n${days.join("\n")}`);
    expect(rows()).toHaveLength(8);
    expect(screen.getByText("First 8 of 500 rows")).toBeTruthy();
    // A very long table opens in steps, for the phone draws every row it shows.
    await fireEvent.press(button("Show 200 rows"));
    expect(rows()).toHaveLength(200);
    await fireEvent.press(button("Show 200 more"));
    await fireEvent.press(button("Show 100 more"));
    expect(rows()).toHaveLength(500);
    expect(screen.getByText("All 500 rows")).toBeTruthy();
    await fireEvent.press(button("Show first 8 rows"));
    expect(rows()).toHaveLength(8);
  });

  it("chat-markdown realtime", async () => {
    // The reply as it streams in, cut at every seventh character: each cut is drawn over the one before.
    const text = RANK.join("\n\n");
    const at = (end: number) => (
      <OutputMessage label="Chief" streaming>
        <RichText text={text.slice(0, end)} />
      </OutputMessage>
    );
    const { rerender } = await renderIn(at(1));
    for (let end = 8; end < text.length; end += 7) {
      await rerender(wrap(at(end)));
    }
    expect(screen.getByRole("header", { name: "Ranking" })).toBeTruthy();
    expect(screen.getByTestId("caret")).toBeTruthy();
  });

  it("chat-markdown rank-alphas", async () => {
    const onOpen = jest.fn();
    await draw(RANK.join("\n\n"), { onOpen });
    expect(rows()).toHaveLength(2);
    await fireEvent.press(screen.getAllByRole("link", { name: "rev_demo" })[0]!);
    expect(onOpen).toHaveBeenCalledWith("/research/alphas/rev_demo");
    expect(screen.getByText("Open:")).toBeTruthy();
    expect(screen.getByText("rev_demo, mom_demo")).toBeTruthy();
  });

  it("chat-markdown query-data", async () => {
    await draw(QUERY);
    expect(screen.getByText("select 1")).toBeTruthy();
    expect(screen.getByText("sql")).toBeTruthy();
    expect(button("Copy code")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open in Data" })).toBeTruthy();
  });

  it("chat-markdown table-collapsed", async () => {
    await draw(QUERY);
    expect(rows()).toHaveLength(8);
    expect(screen.getByText("First 8 of 24 rows")).toBeTruthy();
    await fireEvent.press(button("Show all 24 rows"));
    expect(rows()).toHaveLength(24);
  });

  it("chat-markdown table-expanded", async () => {
    await draw(QUERY, { view: { expandTables: true } });
    expect(rows()).toHaveLength(24);
    await fireEvent.press(button("Show first 8 rows"));
    expect(rows()).toHaveLength(8);
  });

  it("chat-markdown table-expanded in Vietnamese", async () => {
    await draw(QUERY, { view: { expandTables: true } }, "vi");
    expect(screen.getByText("Cả 24 dòng")).toBeTruthy();
    expect(button("Chỉ hiện 8 dòng đầu")).toBeTruthy();
  });

  it("chat-markdown chart-table", async () => {
    await draw(RANK.join("\n\n"), { view: { chartAsTable: true } });
    expect(screen.queryByText("Open it on the PC")).toBeNull();
    expect(screen.getByText("2026-09-16")).toBeTruthy();
    expect(screen.getByText("1.3\u00a0%")).toBeTruthy();
    // mom_demo has one value less.
    expect(screen.getByText("-")).toBeTruthy();
    await fireEvent.press(screen.getByText("Chart"));
    expect(screen.getByText("Open it on the PC")).toBeTruthy();
  });

  it("chat-markdown chart-table in Vietnamese", async () => {
    await draw(RANK.join("\n\n"), { view: { chartAsTable: true } }, "vi");
    expect(screen.getByText("Ngày")).toBeTruthy();
    expect(screen.getByText("Bảng")).toBeTruthy();
  });

  it("chat-markdown link-hover", async () => {
    await draw("See [rev_demo](/research/alphas/rev_demo) now.");
    const link = screen.getByRole("link", { name: "rev_demo" });
    expect(link.props.accessibilityHint).toBe("/research/alphas/rev_demo");
    expect(screen.queryByText("/research/alphas/rev_demo")).toBeNull();
    // A phone has no pointer to rest on a link: a long press shows where it goes.
    await fireEvent(link, "longPress");
    expect(screen.getByText("/research/alphas/rev_demo")).toBeTruthy();
    await fireEvent(screen.getByRole("link", { name: "rev_demo" }), "longPress");
    expect(screen.queryByText("/research/alphas/rev_demo")).toBeNull();
  });
});

describe("the states of a reply in Vietnamese", () => {
  const vi = (text: string, props: Partial<MarkdownReplyProps> = {}) => draw(text, props, "vi");

  it.each(["loading", "image-failed", "image-viewer", "plot"])("chat-markdown %s in Vietnamese", async () => {
    await vi(PLOT);
    expect(screen.getByLabelText("Ảnh: Drawdown of mom_demo")).toBeTruthy();
    expect(screen.getByText("Hãy mở trên PC")).toBeTruthy();
  });

  it("chat-markdown error in Vietnamese", async () => {
    await renderIn(<ErrorRow reason="The harness could not answer." onRetry={noop} />, "light", "vi");
    expect(screen.getByText("Harness không trả lời được.")).toBeTruthy();
    expect(button("Thử lại")).toBeTruthy();
  });

  it("chat-markdown slow in Vietnamese", async () => {
    await renderIn(<ToolCall kind="mcp" title="Used a tool" status="running" output="" />, "light", "vi");
    expect(button("Đã dùng một công cụ Đang chạy")).toBeTruthy();
  });

  it("chat-markdown large in Vietnamese", async () => {
    await vi(`| Day | Bars |\n|---|---|\n${"| day | 1 |\n".repeat(500)}`);
    expect(screen.getByText("8 dòng đầu trong 500 dòng")).toBeTruthy();
    await fireEvent.press(button("Hiện 200 dòng"));
    expect(button("Xem thêm 200")).toBeTruthy();
  });

  it("chat-markdown realtime in Vietnamese", async () => {
    const at = (parts: number) => <MarkdownReply text={RANK.slice(0, parts).join("\n\n")} />;
    const { rerender } = await renderIn(at(2), "light", "vi");
    expect(screen.queryByText("Hãy mở trên PC")).toBeNull();
    await rerender(wrap(at(5), "light", "vi"));
    expect(screen.getByText("Hãy mở trên PC")).toBeTruthy();
  });

  it("chat-markdown rank-alphas in Vietnamese", async () => {
    await vi(RANK.join("\n\n"));
    expect(screen.getByText("Biểu đồ")).toBeTruthy();
    expect(screen.getByLabelText("Bảng: Rank, Alpha, Return")).toBeTruthy();
  });

  it("chat-markdown query-data in Vietnamese", async () => {
    await vi(QUERY);
    expect(screen.getByLabelText("Mã, sql")).toBeTruthy();
    expect(button("Sao chép mã")).toBeTruthy();
  });

  it("chat-markdown table-collapsed in Vietnamese", async () => {
    await vi(QUERY);
    expect(screen.getByText("8 dòng đầu trong 24 dòng")).toBeTruthy();
    expect(button("Bars").props.accessibilityHint).toBe("Sắp xếp theo cột này");
  });

  it("chat-markdown link-hover in Vietnamese", async () => {
    // The address stays as it is, also when it reads like a word of the app.
    await vi("See [Cancel](/research) now.", { view: { hover: "/research" } });
    expect(screen.getByRole("link", { name: "Cancel" })).toBeTruthy();
    expect(screen.getByText("/research")).toBeTruthy();
  });
});

describe("a link in a reply", () => {
  it.each(["https://example.com/x", "http://127.0.0.1:7878/", "//example.com", "javascript:alert(1)", "file:///etc/hosts", "intent://x", "/\\example.com"])("does not open %s", async (address) => {
    const onOpen = jest.fn();
    await draw(`Go [there](${address}) now.\n\n![pic](${address})`, { onOpen });
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByRole("image")).toBeNull();
    expect(onOpen).not.toHaveBeenCalled();
  });

  it("shows the first four of a long group", async () => {
    await draw(`Open: ${Array.from({ length: 7 }, (_, at) => `[a${at}](/research/alphas/a${at})`).join(" · ")}`);
    expect(screen.getAllByRole("link")).toHaveLength(4);
    await fireEvent.press(button("+3 more"));
    expect(screen.getAllByRole("link")).toHaveLength(7);
    await fireEvent.press(button("Show fewer"));
    expect(screen.getAllByRole("link")).toHaveLength(4);
  });
});

describe("a table in a reply", () => {
  const column = () => rows().map((row) => row.children.length);

  it("sorts up, down and back as it was written, and says which", async () => {
    await draw("| Name | Bars |\n|---|---|\n| b | 1,200 |\n| a | -3 |\n| c | 40 |");
    const cells = () => screen.getAllByText(/^(1,200|-3|40)$/).map((cell) => cell.props.children).flat();
    const head = () => button("Bars");
    expect(cells()).toEqual(["1,200", "-3", "40"]);
    await fireEvent.press(head());
    expect(cells()).toEqual(["-3", "40", "1,200"]);
    expect(head().props.accessibilityHint).toBe("Sorted ascending");
    await fireEvent.press(head());
    expect(cells()).toEqual(["1,200", "40", "-3"]);
    expect(head().props.accessibilityHint).toBe("Sorted descending");
    await fireEvent.press(head());
    expect(cells()).toEqual(["1,200", "-3", "40"]);
  });

  it("draws a row with missing cells as wide as the others", async () => {
    await draw("| A | B | C |\n|---|---|---|\n| 1 |\n| 1 | 2 | 3 | 4 |");
    expect(new Set(column())).toEqual(new Set([3]));
  });

  it("reads the figure of a cell, and puts a cell without one last", () => {
    expect([figureOf("+12.4 %"), figureOf("1,200"), figureOf("\u22123.5"), figureOf("n/a")]).toEqual([12.4, 1200, -3.5, null]);
    const text = (value: string) => value;
    expect(sortRows(["n/a", "2", "10"], text, true, "ascending")).toEqual(["2", "10", "n/a"]);
    expect(sortRows(["n/a", "2", "10"], text, true, "descending")).toEqual(["10", "2", "n/a"]);
    expect(sortRows(["b2", "a10", "a9"], text, false, "ascending")).toEqual(["a9", "a10", "b2"]);
  });
});

describe("the table of a chart", () => {
  it("numbers the points without a start, and names the categories of bars", () => {
    const series = [{ name: "s", values: [1, null] }];
    const base: Omit<ChartSpec, "type"> = { title: "", format: "number", start: null, stepDays: 1, categories: [], series };
    const words = (chart: ChartSpec) => chartRows(chart).rows.map((row) => row.map(cellText));
    expect(chartRows({ ...base, type: "line" }).head).toEqual(["Point", "s"]);
    expect(words({ ...base, type: "line" })).toEqual([["1", "1.00"], ["2", "-"]]);
    expect(words({ ...base, type: "bar", categories: ["Jan", "Feb"] })).toEqual([["Jan", "1.00"], ["Feb", "-"]]);
  });
});

describe("a long or broken answer", () => {
  const count = (node: unknown): number => {
    if (Array.isArray(node)) {
      return node.reduce<number>((sum, child) => sum + count(child), 0);
    }
    return node && typeof node === "object" ? 1 + count((node as { children?: unknown }).children) : 0;
  };
  const SIZE = 200_000;
  const fill = (piece: string) => piece.repeat(Math.ceil(SIZE / piece.length)).slice(0, SIZE);

  it.each([
    ["plain text", fill("A line of words about BTC/USDT. ")],
    ["short lines", fill("a\n")],
    ["short paragraphs", fill("a\n\n")],
    ["headings", fill("# a\n")],
    ["code that is never closed", `\`\`\`python\n${fill("x = 1\n")}`],
    ["one line of code", `\`\`\`\n${fill("x")}`],
    ["a table with missing cells", `| a | b | c |\n|---|---|---|\n${fill("| 1 |\n")}`],
    ["a table row of bars", `| a |\n|---|\n${fill("|")}`],
    ["a list that goes deeper", Array.from({ length: 600 }, (_, at) => `${" ".repeat(at)}- a`).join("\n")],
    ["quotes in quotes", fill("> ")],
    ["links", fill("[a](/research/x) ")],
    ["a group of links", `Open: ${fill("[a](/research/x) · ")}`],
    ["marks that open", fill("**`[")],
    ["pictures", fill("![a](img:b)\n\n")],
  ])("of 200 KB is drawn at once and in part: %s", async (_, text) => {
    // How much is drawn, not how long it took here: the time to read a text has its own test (richparse.test.ts).
    await draw(text);
    expect(count(screen.toJSON())).toBeLessThan(6_000);
  });

  it("shows the rest when asked, and Copy still takes all of it", async () => {
    const text = Array.from({ length: 900 }, (_, at) => `line ${at}`).join("\n\n");
    await renderIn(
      <OutputMessage label="Chief" copy={text}>
        <MarkdownReply text={text} />
      </OutputMessage>,
    );
    expect(screen.queryByText("line 899")).toBeNull();
    for (let more = screen.queryByRole("button", { name: /^Show more/ }); more; more = screen.queryByRole("button", { name: /^Show more/ })) {
      await fireEvent.press(more);
    }
    expect(screen.getByText("line 899")).toBeTruthy();
    expect(button("Copy reply")).toBeTruthy();
  });

  it("opens long code in steps", async () => {
    await draw(`\`\`\`\n${Array.from({ length: 450 }, (_, at) => `row${at}`).join("\n")}\n\`\`\``);
    expect(screen.queryByText(/row449/)).toBeNull();
    await fireEvent.press(button("Show more of the code"));
    await fireEvent.press(button("Show more of the code"));
    expect(screen.getByText(/row449/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Show more/ })).toBeNull();
  });
});
