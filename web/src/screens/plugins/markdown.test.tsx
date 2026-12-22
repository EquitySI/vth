import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MarkdownText, mdSpans, parseMarkdown, pictureResolver } from "./parts/Words";

// A description is markdown drawn with no HTML (FINAL-04): a script tag is the characters it is, a link opens only an
// https address, and a picture comes only from the core's asset route.

const ASSETS = "/api/v1/plugins/assets/github/3f9a7c1e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a/page/equitysi/yahoo-chart";

function draw(text: string, listed: string[] = [`${ASSETS}/assets/cover.png`]) {
  return render(<MarkdownText label="Description" text={text} limit={8_000} pictureOf={pictureResolver(listed)} expanded={false} onToggle={() => undefined} />);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the markdown of a description", () => {
  it("reads headings, paragraphs, lists, quotes, code and the inline marks", () => {
    const blocks = parseMarkdown("# Title\n\nOne line\nand the next.\n\n- a\n- **b**\n\n1. first\n2. `second`\n\n> said\n\n```\nvth run\n```");
    expect(blocks.map((block) => block.kind)).toEqual(["heading", "p", "ul", "ol", "quote", "code"]);
    expect(blocks[1]).toEqual({ kind: "p", spans: [{ kind: "text", text: "One line and the next." }] });
    expect(mdSpans("a *b* _c_ **d** `e`").map((span) => span.kind)).toEqual(["text", "em", "text", "em", "text", "strong", "text", "code"]);
  });

  it("keeps a link only to an https address; any other address is its words", () => {
    expect(mdSpans("[docs](https://example.com/docs)")).toEqual([{ kind: "link", text: "docs", address: "https://example.com/docs" }]);
    expect(mdSpans("[run](javascript:alert(1))").some((span) => span.kind === "link")).toBe(false);
    expect(mdSpans("[plain](http://example.com)")).toEqual([{ kind: "text", text: "plain" }]);
  });

  it("draws a script tag and HTML as the text they are", () => {
    const { container } = draw('Candles.\n<script>alert("not run")</script> <b>not bold</b>\n\n<img src=x onerror=alert(1)>');
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("group", { name: "Description" }).textContent).toContain('<script>alert("not run")</script> <b>not bold</b>');
    expect(screen.getByText(/<img src=x onerror=alert\(1\)>/)).toBeInTheDocument();
  });

  it("draws a picture of the entry's assets from the asset route", async () => {
    const fetched: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        fetched.push(url);
        return new Response(new Uint8Array([137, 80, 78, 71]), { status: 200, headers: { "content-type": "image/png" } });
      }),
    );
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:http://localhost/one", revokeObjectURL: () => undefined }));
    draw("Before.\n\n![The chart of one symbol](assets/chart.png)\n\nAfter.");
    const picture = await screen.findByRole("img", { name: "The chart of one symbol" });
    await waitFor(() => expect(picture.tagName).toBe("IMG"));
    expect(picture.getAttribute("src")).toBe("blob:http://localhost/one");
    expect(fetched).toEqual([`${ASSETS}/assets/chart.png`]);
  });

  it("draws no picture from another address, only its alt text", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    draw("![tracker](https://example.com/pixel.png)\n\n![up](../secret.png)");
    expect(screen.getByText("Picture not shown: tracker")).toBeInTheDocument();
    expect(screen.getByText("Picture not shown: up")).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("resolves a picture only beside the entry's own pictures", () => {
    const of = pictureResolver([`${ASSETS}/assets/cover.png`]);
    expect(of("assets/shot-1.png")).toBe(`${ASSETS}/assets/shot-1.png`);
    expect(of("./assets/a/b.webp")).toBe(`${ASSETS}/assets/a/b.webp`);
    expect(of("assets/../index.json")).toBeNull();
    expect(of("/etc/passwd")).toBeNull();
    expect(pictureResolver([])("assets/shot-1.png")).toBeNull();
  });
});
