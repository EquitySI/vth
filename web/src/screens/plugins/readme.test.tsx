import { act, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import page from "../../../index.html?raw";
import type { CatalogEntryText, CatalogItem } from "../../api/plugins";
import { ApiError } from "../../design/contract/common";
import { LanguageProvider } from "../../i18n";
import { readPluginsAddress } from "./address";
import { Detail } from "./Detail";
import { Plugins } from "./Plugins";
import { DNSE, fakeApi, listing, SHA, SHA2, TIGHT, TIGHT_ROW, YAHOO } from "./testing";

// The detail page of a plugin is its README (FINAL-5112): which text it asks for, the README with its pictures in place,
// what a hostile one cannot do, and every state. The parser has its own test (`parts/readme.test.ts`).

vi.setConfig({ testTimeout: 30_000 });
configure({ asyncUtilTimeout: 5_000 });

const PATH = "page/equitysi/yahoo-chart";
const url = (file: string, revision = SHA2) => `/api/v1/plugins/assets/github/${revision}/${PATH}/assets/${file}`;
const ITEM: CatalogItem = { ...YAHOO, cover: { url: url("cover.png", SHA), alt: "The cover words" } };

type Readme = NonNullable<CatalogEntryText["readme"]>;

function entry(description: string | null, readme: Partial<Readme> | null = {}, over: Partial<CatalogEntryText> = {}): CatalogEntryText {
  return {
    id: YAHOO.id,
    kind: "js",
    title: YAHOO.title,
    version: "1.1.0",
    commit: SHA2,
    description,
    changelog: "## 1.1.0\nfaster\n",
    readme: readme === null ? null : { state: "ready", from: "release", version: "1.1.0", commit: SHA2, cut: false, pictures: [], ...readme },
    cover: ITEM.cover,
    screenshots: [
      { url: url("shot-1.png", SHA), alt: "Screen one" },
      { url: url("shot-2.png", SHA), alt: "Screen two" },
    ],
    ...over,
  };
}

/** The detail of one item; `answer` gives the entry of a version. */
function open(answer: (version: string) => Promise<CatalogEntryText> | CatalogEntryText, { item = ITEM, version = "1.1.0", lang = "en" as "en" | "vi" } = {}) {
  const api = fakeApi({ catalog: listing([item]), profiles: [TIGHT_ROW] });
  const asked: [string, string][] = [];
  const read = vi.fn(async (id: string, { version: of }: { version: string }) => {
    asked.push([id, of]);
    return answer(of);
  });
  api.entry.mockImplementation(read as never);
  const at = (of: string) => (
    <LanguageProvider initial={lang}>
      <MemoryRouter>
        <Plugins
          api={api}
          now={() => "2026-12-15T09:00:00Z"}
          copy={() => undefined}
          installed={async () => []}
          address={readPluginsAddress(new URLSearchParams(`item=${item.id}&version=${of}`), "/plugins")}
          navigate={() => undefined}
          detail={(context) => <Detail context={context} api={api} id={item.id} version={of} now={() => "2026-12-15T09:00:00Z"} onBack={() => undefined} onVersion={() => undefined} />}
        />
      </MemoryRouter>
    </LanguageProvider>
  );
  const view = render(at(version));
  return { asked, show: (of: string) => view.rerender(at(of)) };
}

const region = (name = "README") => screen.findByRole("region", { name });

let requests: string[];
let answered: (url: string) => Response;

beforeEach(() => {
  requests = [];
  answered = () => new Response("png", { headers: { "content-type": "image/png" } });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (at: string) => {
      requests.push(at);
      return answered(at);
    }),
  );
  let made = 0;
  vi.spyOn(URL, "createObjectURL").mockImplementation(() => `blob:http://localhost/${(made += 1)}`);
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** The picture once it is drawn: until then a quiet block has its name. */
const picture = (root: HTMLElement, name: string) =>
  waitFor(() => {
    const found = within(root).getByRole("img", { name });
    expect(found.tagName).toBe("IMG");
    return found;
  });

/** That these stand on the page in this order. */
function inOrder(elements: readonly (Element | null | undefined)[]) {
  for (const [at, one] of elements.slice(1).entries()) {
    expect(elements[at]!.compareDocumentPosition(one!) & Node.DOCUMENT_POSITION_FOLLOWING, `${at} before ${at + 1}`).toBeTruthy();
  }
}

describe("the page", () => {
  it("has the marks, the summary, the README, the other pictures, the install, the changelog and what it needs, in this order", async () => {
    open(() => entry("What it draws."));
    const readme = await region();
    await screen.findByText("What it draws.");
    inOrder([
      screen.getAllByText("Official - EquitySI")[0],
      screen.getByText(ITEM.summary),
      readme,
      screen.getByRole("figure", { name: /^Pictures of yahoo-chart/ }),
      screen.getByRole("heading", { level: 2, name: "How to install" }),
      screen.getByRole("region", { name: "How to install" }),
      screen.getByRole("heading", { level: 2, name: "Changelog" }),
      screen.getByRole("heading", { level: 2, name: "What it needs" }),
    ]);
    expect(within(readme).getByText("What it draws.")).toBeInTheDocument();
  });

  it("has a profile's fields between the pictures and the install", async () => {
    open(() => entry("A market.", {}, { id: TIGHT.id }), { item: { ...TIGHT, cover: ITEM.cover, installed: true, current: "1.0.0" }, version: "1.0.0" });
    const readme = await region();
    inOrder([readme, screen.getByRole("figure", { name: /^Pictures of/ }), await screen.findByRole("heading", { level: 2, name: "Profile" }), screen.getByRole("heading", { level: 2, name: "How to install" })]);
  });

  it("is the same for a plugin that is installed", async () => {
    open(() => entry("Text ![Chart](assets/chart.png)", { pictures: [{ file: "assets/chart.png", url: url("chart.png") }] }), { item: { ...ITEM, installed: true, current: "1.1.0" } });
    expect(await picture(await region(), "Chart")).toHaveAttribute("src", expect.stringMatching(/^blob:/));
    expect(screen.getAllByText("Installed 1.1.0").length).toBeGreaterThan(0);
  });
});

describe("which text", () => {
  it("asks for the version shown, and again when it changes; an answer that comes late is not drawn", async () => {
    let late: (value: CatalogEntryText) => void = () => undefined;
    const { asked, show } = open((version) => (version === "1.0.0" ? new Promise((done) => (late = done)) : entry("The new text.")), { version: "1.0.0" });
    await waitFor(() => expect(asked).toEqual([[YAHOO.id, "1.0.0"]]));
    show("1.1.0");
    expect(await screen.findByText("The new text.")).toBeInTheDocument();
    expect(asked).toEqual([
      [YAHOO.id, "1.0.0"],
      [YAHOO.id, "1.1.0"],
    ]);
    await act(async () => late(entry("The old text.")));
    expect(screen.queryByText("The old text.")).toBeNull();
  });

  it("draws the description of a version 1 entry in the same way, under its own name", async () => {
    open(() => entry("## Use\n\n**Bold** <b>x</b>", null));
    const description = await region("Description");
    expect(within(description).getByRole("heading", { level: 2, name: "Use" })).toBeInTheDocument();
    expect(description.querySelector("strong")).toHaveTextContent("Bold");
    expect(description.querySelector("b")).toBeNull();
    expect(screen.queryByRole("region", { name: "README" })).toBeNull();
    expect(screen.getByRole("heading", { level: 2, name: "Changelog" })).toBeInTheDocument();
  });

  it("says that a version 1 entry has no description", async () => {
    open(() => entry(null, null, { changelog: null }));
    expect(within(await region("Description")).getByText("The author wrote no description.")).toBeInTheDocument();
    expect(screen.getByText("The author wrote no changelog.")).toBeInTheDocument();
  });
});

const NEEDS: NonNullable<CatalogEntryText["needs"]> = { hosts: [], permissions: [], credentials: [], sends: "" };
const notes = (...versions: string[]) => versions.map((version) => ({ version, text: `Note of ${version}.` }));
const section = (name: string) => screen.getByRole("heading", { level: 2, name }).parentElement!;
const part = (name: string) => within(section("What it needs")).getByRole("heading", { level: 3, name }).parentElement!;

describe("the changelog", () => {
  const SEVEN = ["1.6.0", "1.5.0", "1.4.0", "1.3.0", "1.2.0", "1.1.0", "1.0.0"];

  it("has a block for each version, newest first: 5 of 7, then all, then 5 again", async () => {
    open(() => entry("Text.", {}, { changes: notes(...SEVEN) }));
    const list = await screen.findByRole("list", { name: "Changelog" });
    const versions = () => within(list).getAllByRole("listitem").map((block) => block.textContent!.slice(0, 5));
    expect(versions()).toEqual(SEVEN.slice(0, 5));
    expect(within(list).getAllByRole("listitem")[0]).toHaveTextContent("Note of 1.6.0.");
    fireEvent.click(screen.getByRole("button", { name: /^Show all 7/ }));
    expect(versions()).toEqual(SEVEN);
    fireEvent.click(screen.getByRole("button", { name: /^Show fewer/ }));
    expect(versions()).toEqual(SEVEN.slice(0, 5));
  });

  it("has no button for 5 versions", async () => {
    open(() => entry("Text.", {}, { changes: notes(...SEVEN.slice(0, 5)) }));
    expect(within(await screen.findByRole("list", { name: "Changelog" })).getAllByRole("listitem")).toHaveLength(5);
    expect(screen.queryByRole("button", { name: /^Show (all|fewer)/ })).toBeNull();
  });

  it("marks the version on the page and a withdrawn one, and no other", async () => {
    const versions = ITEM.versions.map((row) => ({ ...row, yanked: row.version === "1.0.0" }));
    open(() => entry("Text.", {}, { changes: notes("1.2.0", "1.1.0", "1.0.0") }), { item: { ...ITEM, versions } });
    const blocks = within(await screen.findByRole("list", { name: "Changelog" })).getAllByRole("listitem");
    expect(blocks.map((block) => [within(block).queryByText("Shown") !== null, within(block).queryByText("Withdrawn") !== null])).toEqual([
      [false, false],
      [true, false],
      [false, true],
    ]);
  });

  it("is plain text: a tag and markdown are the characters they are", async () => {
    open(() => entry("Text.", {}, { changes: [{ version: "1.1.0", text: "<b>Faster</b>\n**now** <img src=x>" }] }));
    const block = within(await screen.findByRole("list", { name: "Changelog" })).getByRole("listitem");
    expect(block).toHaveTextContent("<b>Faster</b> **now** <img src=x>");
    expect(block.querySelector("b, strong, img")).toBeNull();
  });

  it("says when there is none, and shows the one text of a version 1 entry", async () => {
    const { show } = open((version) => (version === "1.1.0" ? entry("Text.", {}, { changes: [], changelog: null }) : entry("Text.", null, { changes: [], changelog: "All of it." })));
    expect(await screen.findByText("The author wrote no changelog.")).toBeInTheDocument();
    show("1.0.0");
    expect(await screen.findByRole("group", { name: "Changelog" })).toHaveTextContent("All of it.");
    expect(screen.queryByText("The author wrote no changelog.")).toBeNull();
  });
});

describe("what it needs", () => {
  it("is what the manifest of the version says: hosts, permissions, credentials and the author's words", async () => {
    const needs = { hosts: ["wss://stream.example"], permissions: ["market.read"], credentials: ["API_KEY"], sends: "The <b>symbols</b> you chart." };
    open(() => entry("Text.", {}, { needs }), { item: { ...ITEM, hosts: ["https://latest.example"], permissions: ["usage.read"] } });
    await screen.findByText("API_KEY");
    expect(within(part("Connects to")).getByRole("list")).toHaveTextContent("wssstream.example");
    expect(part("Permissions")).toHaveTextContent("market.read");
    expect(part("Credentials")).toHaveTextContent("API_KEY");
    expect(part("What it sends").querySelector("blockquote")).toHaveTextContent("The <b>symbols</b> you chart.");
    expect(section("What it needs")).not.toHaveTextContent(/latest\.example|usage\.read|As the catalog lists it/);
  });

  it.each([
    ["js", "Nothing: it cannot reach the internet.", "Nothing leaves this computer."],
    ["connector", "It names no host. The list is the author's statement; vth does not enforce it.", "The author names nothing."],
    ["execution", "It names no host. The list is the author's statement; vth does not enforce it.", "The author names nothing."],
    ["source", "It names no host. The list is the author's statement; vth does not enforce it.", "The author names nothing."],
    ["dataset", "It names no host.", "The author names nothing."],
    ["profile", "Nothing: it is a file of settings.", "Nothing leaves this computer."],
  ] as const)("says it in words when a %s names nothing", async (kind, host, sends) => {
    const plugin_kind = kind === "js" ? "page" : kind === "source" ? "dataset" : kind;
    open(() => entry("Text.", {}, { needs: NEEDS }), { item: { ...ITEM, kind, plugin_kind, hosts: ["https://latest.example"] } });
    await waitFor(() => expect(part("Connects to")).toHaveTextContent(new RegExp(`^Connects to${host.replace(/[.]/g, "\\.")}$`)));
    expect(part("Credentials")).toHaveTextContent(/^CredentialsNone\.$/);
    expect(part("What it sends")).toHaveTextContent(`What it sends${sends}`);
    expect(within(section("What it needs")).queryByRole("heading", { name: "Permissions" }) !== null).toBe(kind === "js");
    if (kind === "js") expect(part("Permissions")).toHaveTextContent("It asks for no permission.");
  });

  it("keeps the part of the catalog line when the manifest is not known, and says so", async () => {
    open(() => entry("Text.", {}, { needs: null }), { item: { ...ITEM, hosts: ["https://latest.example"] } });
    await screen.findByText("Text.");
    expect(section("What it needs")).toHaveTextContent("As the catalog lists it for the latest version. The review before a change shows what the chosen version asks for.");
    expect(part("Connects to")).toHaveTextContent("latest.example");
    expect(part("Permissions")).toHaveTextContent("market.read");
    expect(within(section("What it needs")).queryByRole("heading", { name: /Credentials|What it sends/ })).toBeNull();
  });

  it("has every sentence in Vietnamese", async () => {
    open(() => entry("Text.", {}, { needs: NEEDS, changes: notes(...["9.0.0", "8.0.0", "7.0.0", "6.0.0", "5.0.0", "1.1.0"]) }), { item: { ...ITEM, kind: "connector", plugin_kind: "connector" }, lang: "vi" });
    expect(await screen.findByText("Không nêu máy chủ nào. Danh sách này là lời khai của tác giả; vth không bắt buộc gói tuân theo.")).toBeInTheDocument();
    expect(screen.getByText("Tác giả không nêu gì.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Hiện cả 6/ })).toBeInTheDocument();
  });
});

describe("the pictures", () => {
  it("stand where the author put them, read once from the address the server gave, and are not shown again below", async () => {
    const shot = { file: "assets/shot-1.png", url: url("shot-1.png") };
    open(() => entry("First words.\n\n![One chart](./assets/shot-1.png)\n\nLast words.\n\n![Again](assets/shot-1.png)", { pictures: [shot] }));
    const readme = await region();
    const chart = await picture(readme, "One chart");
    inOrder([within(readme).getByText("First words."), chart, within(readme).getByText("Last words."), within(readme).getByRole("img", { name: "Again" })]);
    expect(chart.getAttribute("src")).toMatch(/^blob:/);
    expect(within(readme).getByText("One chart").tagName).toBe("FIGCAPTION");
    expect(requests.filter((at) => at.includes(SHA2))).toEqual([shot.url]);
    const viewer = screen.getByRole("figure", { name: /^Pictures of yahoo-chart/ });
    expect(within(viewer).getAllByRole("tab").map((tab) => tab.getAttribute("aria-label"))).toEqual(["Cover", "Screenshot 2"]);
  });

  it("the strip goes when the README places them all", async () => {
    const pictures = ["cover.png", "shot-1.png", "shot-2.png"].map((file) => ({ file: `assets/${file}`, url: url(file) }));
    open(() => entry(pictures.map(({ file }) => `![x](${file})`).join("\n"), { pictures }));
    await waitFor(async () => expect(within(await region()).getAllByRole("img")).toHaveLength(3));
    expect(screen.queryByRole("figure", { name: /^Pictures of/ })).toBeNull();
  });

  it("only a file the server lists is drawn: any other is its words and asks nobody", async () => {
    open(() => entry("![Not listed](assets/other.png)\n\n![Far](https://evil.example/p.png)\n\n![](assets/none.png)\n\n![Listed far](assets/far.png)", { pictures: [{ file: "assets/far.png", url: "https://evil.example/far.png" }] }));
    const readme = await region();
    expect(await within(readme).findByText("Picture not shown: Not listed")).toBeInTheDocument();
    expect(within(readme).getByText("Picture not shown: Far")).toBeInTheDocument();
    expect(within(readme).getByText("Picture not shown")).toBeInTheDocument();
    expect(await within(readme).findByRole("img", { name: "Listed far. Image unavailable" })).toBeInTheDocument();
    expect(readme.querySelector("img")).toBeNull();
    expect(requests.filter((at) => !at.startsWith("/api/v1/plugins/assets/github/"))).toEqual([]);
    expect(requests.some((at) => at.includes("other.png") || at.includes("none.png"))).toBe(false);
  });

  it("one that cannot be read, or is no picture, is Image unavailable", async () => {
    answered = (at) => (at.includes("gone.png") ? new Response("{}", { status: 422 }) : new Response("png", { headers: { "content-type": "image/png" } }));
    const pictures = ["gone.png", "broken.png"].map((file) => ({ file: `assets/${file}`, url: url(file) }));
    open(() => entry("![Gone](assets/gone.png)\n\n![Broken](assets/broken.png)", { pictures }));
    const readme = await region();
    expect(await within(readme).findByRole("img", { name: "Gone. Image unavailable" })).toBeInTheDocument();
    fireEvent.error(await picture(readme, "Broken"));
    expect(within(readme).getByRole("img", { name: "Broken. Image unavailable" })).toBeInTheDocument();
  });

  it("reads at most 12", async () => {
    const pictures = Array.from({ length: 14 }, (_, at) => ({ file: `assets/p${at}.png`, url: url(`p${at}.png`) }));
    open(() => entry(pictures.map(({ file }) => `![x](${file})`).join("\n\n"), { pictures }));
    await waitFor(() => expect(requests.filter((at) => at.includes("/assets/p"))).toHaveLength(12));
    expect(await screen.findAllByText("Picture not shown: x")).toHaveLength(2);
  });
});

const HOSTILE = [
  '<script>alert("not run")</script>',
  "<script>alert(1)",
  "<style>body{display:none}</style>",
  '<iframe src="https://evil.example"></iframe>',
  '<form action="https://evil.example"><button>Send</button><input autofocus onfocus=alert(1)></form>',
  "<img src=x onerror=alert(1)>",
  '<img src="x" onerror="alert(1)"',
  "<svg onload=alert(1)></svg>",
  '<a href="javascript:alert(1)">click</a>',
  "<scr<script>ipt>alert(1)</script>",
  "`<script>alert(1)</script>`",
  "```\n<iframe src=x></iframe>\n```",
  "&lt;script&gt;alert(1)&lt;/script&gt;",
  "[a](javascript:alert(1)) [b](data:text/html,x) [c](http://example.com) [d](https://good.example@evil.example/x) [e](https:///x) [f](/settings)",
  "[Good](https://example.com/a) and https://example.com/b",
  "[https://good.example](https://evil.example/x)",
  "![p](https://evil.example/p.png) ![q](data:image/png;base64,AA) ![r](/api/v1/plugins/assets/github/abc/page/other/x/assets/a.png)",
  "[![CI](https://img.example/x.svg)](https://github.com/a/b)",
  "| [x](javascript:alert(1)) ![p](https://evil.example/p.png) | b |\n|---|---|\n| <script>1</script> |",
  "![Chart](assets/chart.png)",
].join("\n\n");

describe("a hostile README", () => {
  it("is words: no element of its own, no picture but a blob: one, no request elsewhere, links only to https", async () => {
    open(() => entry(HOSTILE, { pictures: [{ file: "assets/chart.png", url: url("chart.png") }] }));
    const readme = await region();
    await picture(readme, "Chart");
    expect(document.querySelectorAll("script, style, iframe, form, object, embed, base, meta[http-equiv]").length - document.head.querySelectorAll("script, style, base, meta[http-equiv]").length).toBe(0);
    expect(readme.querySelector("button, input, svg[onload], [onclick], [onerror], [style]")).toBeNull();
    expect([...document.querySelectorAll("img")].filter((image) => !(image.getAttribute("src") ?? "").startsWith("blob:"))).toEqual([]);
    expect(requests.filter((at) => !at.startsWith("/api/v1/plugins/assets/github/"))).toEqual([]);
    expect(requests.some((at) => at.includes("/page/other/"))).toBe(false);
    const links = within(readme).getAllByRole("link");
    expect(links.map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      ["Good", "https://example.com/a"],
      ["https://example.com/b", "https://example.com/b"],
      ["https://evil.example/x", "https://evil.example/x"],
      ["CI", "https://github.com/a/b"],
    ]);
    for (const link of links) {
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
      expect(link).toHaveAttribute("title", link.getAttribute("href"));
    }
    expect(within(readme).getByText("HTML in this README is not shown.")).toBeInTheDocument();
  });

  it("fills a short row, reads the boxes of tasks, and shows code letter by letter", async () => {
    open(() => entry("| a | b | c |\n|:-:|--:|---|\n| 1 |\n\n- [x] Ship *it*\n- [ ] Rest\n\n5. five\n\n```\n<b>  two  spaces</b>\n```"));
    const readme = await region();
    const cells = [...(await within(readme).findByRole("table")).querySelectorAll("tbody td")] as HTMLTableCellElement[];
    expect(cells.map((cell) => [cell.textContent, cell.colSpan])).toEqual([
      ["1", 1],
      ["", 2],
    ]);
    expect(within(readme).getAllByRole("columnheader").map((cell) => cell.dataset.align)).toEqual(["center", "end", "start"]);
    expect(within(readme).getByRole("checkbox", { name: "Ship it" })).toBeChecked();
    expect(within(readme).getByRole("checkbox", { name: "Rest" })).not.toBeChecked();
    for (const box of within(readme).getAllByRole("checkbox")) expect(box).toBeDisabled();
    expect(readme.querySelector("ol")).toHaveAttribute("start", "5");
    expect(readme.querySelector("pre")?.textContent).toBe("<b>  two  spaces</b>");
    expect(within(readme).queryByText("HTML in this README is not shown.")).toBeNull();
  });

  it("has its headings under the page's one, from level 2 to 4, without the plugin's own name", async () => {
    open(() => entry("# Yahoo chart\n\n## Use\n\n### More\n\n#### Deep\n\n##### Deeper"));
    const readme = await region();
    await within(readme).findByText("Use");
    expect([...readme.querySelectorAll("h1, h2, h3, h4, h5, h6")].map((one) => `${one.tagName} ${one.textContent}`)).toEqual(["H2 Use", "H3 More", "H4 Deep", "H4 Deeper"]);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });
});

describe("the states", () => {
  it("loading", async () => {
    open(() => new Promise(() => undefined));
    expect(await screen.findByLabelText("Loading the README")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Changelog" })).toBeNull();
  });

  it("failed: the reason and Retry, also for a refusal, and no word about a changelog", async () => {
    let tries = 0;
    open(() => {
      tries += 1;
      if (tries === 1) throw new ApiError({ code: "REFUSED", message: "README.md is not UTF-8 text", problems: [], retryable: false, command: null });
      return entry("Read at last.");
    });
    const readme = await region();
    expect(await within(readme).findByText("The README did not load")).toBeInTheDocument();
    expect(within(readme).getByText(/README\.md is not UTF-8 text/)).toBeInTheDocument();
    expect(screen.queryByText("The author wrote no changelog.")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Changelog" })).toBeNull();
    fireEvent.click(within(readme).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Read at last.")).toBeInTheDocument();
  });

  it("missing, and one with no word in it", async () => {
    open(() => entry(null, { state: "missing", from: null, version: null, commit: null }, { changelog: null }));
    expect(await within(await region()).findByText("The author wrote no README.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Changelog" })).toBeNull();
  });

  it("empty", async () => {
    open(() => entry("\n \n"));
    expect(await within(await region()).findByText("The author wrote no README.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Changelog" })).toBeInTheDocument();
  });

  it("offline: what this PC lacks, Retry, and no word about a changelog", async () => {
    let tries = 0;
    open(() => {
      tries += 1;
      return tries === 1 ? entry(null, { state: "offline", from: null, version: null, commit: null }, { changelog: null }) : entry("Here again.");
    });
    const readme = await region();
    expect(await within(readme).findByText("Offline")).toBeInTheDocument();
    expect(within(readme).getByText("This PC has no copy of this README and cannot read it now.")).toBeInTheDocument();
    expect(screen.queryByText("The author wrote no changelog.")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Changelog" })).toBeNull();
    fireEvent.click(within(readme).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Here again.")).toBeInTheDocument();
  });

  it("says so when the README is of another version, and only then", async () => {
    const { show } = open((version) => entry("Text.", { version: version === "1.1.0" ? "1.0.0" : null }));
    expect(await screen.findByText("This is the README of version 1.0.0, which this PC has.")).toBeInTheDocument();
    show("1.0.0");
    await waitFor(() => expect(screen.queryByText(/^This is the README of version/)).toBeNull());
    expect(await screen.findByText("Text.")).toBeInTheDocument();
  });

  it("says when it is cut, by the server or here", async () => {
    const { show } = open((version) => (version === "1.1.0" ? entry("Short.", { cut: true }) : entry("a".repeat(8_001))));
    expect(await screen.findByText("Shown up to 8,000 characters; the rest is cut.")).toBeInTheDocument();
    show("1.0.0");
    expect(await screen.findByText("a".repeat(8_000))).toBeInTheDocument();
    expect(screen.getByText("Shown up to 8,000 characters; the rest is cut.")).toBeInTheDocument();
  });

  it("speaks Vietnamese, but for the author's words", async () => {
    const { show } = open(
      (version) =>
        version === "1.1.0"
          ? entry("Cancel <b>x</b>\n\n![Cancel](assets/none.png)", { version: "1.0.0", cut: true })
          : entry(null, { state: "offline", from: null, version: null, commit: null }),
      { item: { ...DNSE, versions: ITEM.versions, latest: "1.1.0" }, lang: "vi" },
    );
    const readme = await region();
    expect(await within(readme).findByText(/^Cancel x$/)).toBeInTheDocument();
    for (const words of ["HTML trong README này không được hiển thị.", "Đây là README của phiên bản 1.0.0, bản mà PC này có.", "Chỉ hiện tối đa 8,000 ký tự; phần còn lại bị cắt.", "Ảnh không được hiển thị: Cancel"]) {
      expect(within(readme).getByText(words)).toBeInTheDocument();
    }
    show("1.0.0");
    expect(await screen.findByText("PC này chưa có bản README này và hiện không đọc được.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Thử lại" })).toBeInTheDocument();
  });
});

describe("the page's content policy", () => {
  it("lets no frame load and a picture come only from this server, data: or blob:", () => {
    expect(page).toContain(`<meta http-equiv="Content-Security-Policy" content="frame-src 'none'; img-src 'self' data: blob:" />`);
  });
});
