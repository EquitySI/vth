import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope } from "../src/api/transport";
import { RichText } from "../src/design/primitives";
import { Chat, forgetChatMemory } from "../src/pages/Chat";
import { ChatTranscript } from "../src/screens/chat/Transcript";
import type { ChatItem } from "../src/screens/chat/items";

// UX11-22: an agent's answer in the chat is the design's Markdown reply (`richtext` over `markdownreply`): headings,
// lists, a quote, a table cut to 8 rows and sortable, code with its language and Copy, links to pages of the app (any
// other address only text), and a picture `img:` of the session, which the Chat page reads from the PC.

const rows = (count: number) =>
  ["| Alpha | Return |", "|---|---:|", ...Array.from({ length: count }, (_, at) => `| a${String(at).padStart(2, "0")} | ${count - at}.0 % |`)].join("\n");

afterEach(() => {
  vi.restoreAllMocks();
});

describe("a reply in Markdown", () => {
  it("cuts a table of more than 8 rows to 8, opens it with Show all, and sorts a column from its header", () => {
    render(<RichText text={`Ranking\n\n${rows(12)}`} />);
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(1 + 8);
    expect(screen.getByText("First 8 of 12 rows")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show all 12 rows" }));
    expect(within(table).getAllByRole("row")).toHaveLength(1 + 12);
    const header = within(table).getByRole("columnheader", { name: /Return/ });
    expect(header).toHaveAttribute("aria-sort", "none");
    fireEvent.click(within(header).getByRole("button"));
    expect(header).toHaveAttribute("aria-sort", "ascending");
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent("a11");
    fireEvent.click(within(header).getByRole("button"));
    expect(header).toHaveAttribute("aria-sort", "descending");
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent("a00");
  });

  it("shows a table of 8 rows whole, with nothing to open", () => {
    render(<RichText text={rows(8)} />);
    expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(9);
    expect(screen.queryByRole("button", { name: /Show all/ })).toBeNull();
  });

  it("draws code with its language and a Copy that puts the code on the clipboard", async () => {
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<RichText text={"```sql\nSELECT count(*) FROM bars\n```"} />);
    expect(screen.getByRole("group", { name: "Code, sql" })).toHaveTextContent("SELECT count(*) FROM bars");
    fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
    expect(writeText).toHaveBeenCalledWith("SELECT count(*) FROM bars");
  });

  it("opens a link to a page of the app through the router, and leaves any other address as text", () => {
    const onOpen = vi.fn();
    render(<RichText text="See [the run](/research/runs/r_1) or [this site](https://example.com/x)." onOpen={onOpen} />);
    fireEvent.click(screen.getByRole("link", { name: "the run" }));
    expect(onOpen).toHaveBeenCalledWith("/research/runs/r_1");
    expect(screen.queryByRole("link", { name: "this site" })).toBeNull();
    expect(screen.getByText(/this site/)).toBeInTheDocument();
  });

  it("draws headings, lists and quotes, with no HTML", () => {
    render(<RichText text={'## Ranking\n\n- one\n- two\n\n> held up\n\n<script>alert("x")</script>'} />);
    expect(screen.getByRole("heading", { name: "Ranking" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText("held up").closest("blockquote")).not.toBeNull();
    expect(document.querySelector("script")).toBeNull();
    expect(screen.getByText(/<script>/)).toBeInTheDocument();
  });

  it("says Picture not available for img:, with its words, where no pictures are read (the dock)", () => {
    render(<RichText text={'![Drawdown of mom_demo](img:plot "Drawdown, January to April")'} />);
    const note = screen.getByRole("note", { name: "Picture not available: Drawdown of mom_demo" });
    expect(note).toHaveTextContent("Drawdown, January to April");
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.queryByText("Image could not load")).toBeNull();
  });

  it("is greyed when it is the part of an answer written before a stop", () => {
    const { container } = render(<RichText text="half" muted />);
    expect(container.querySelector("[data-muted]")).not.toBeNull();
  });
});

describe("an answer in the transcript", () => {
  const answer = (text: string, over: Partial<ChatItem> = {}): ChatItem => ({ id: "m2", kind: "assistant", at: "2026-12-20T07:00:00Z", text, streaming: false, meta: null, line: "07:00 · claude", ...over }) as ChatItem;
  const draw = (items: ChatItem[], onNavigate = vi.fn()) =>
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <ChatTranscript items={items} author="Analyst" now={new Date("2026-12-20T08:00:00Z")} onNavigate={onNavigate} />
        </MemoryRouter>
      </QueryClientProvider>,
    );

  it("is Markdown with Copy for the whole answer and its line; a link goes to the page", () => {
    const onNavigate = vi.fn();
    draw([answer(`Top alphas:\n\n${rows(10)}\n\nOpen [mom_demo](/research/alphas/mom_demo).`)], onNavigate);
    expect(screen.getByRole("button", { name: "Show all 10 rows" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy reply" })).toBeInTheDocument();
    expect(screen.getByText("07:00 · claude")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "mom_demo" }));
    expect(onNavigate).toHaveBeenCalledWith("/research/alphas/mom_demo");
  });

  it("has no Copy and no line while it streams", () => {
    draw([answer("Writ", { streaming: true })]);
    expect(screen.getByText("Writ")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copy reply" })).toBeNull();
    expect(screen.queryByText("07:00 · claude")).toBeNull();
  });
});

describe("the pictures of an answer on the Chat page", () => {
  const AT = "2026-12-20T07:00:00Z";
  const SESSION = { id: "s_1", harness: "claude", model: "m1", reasoning: null, conversation_id: null, title: "Pictures", created_at: AT, updated_at: AT, message_count: 2, bot_id: null, schedule_id: null, home: false };
  const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
  const ready = (id: string) => ({ id, ref: `img:${id}`, state: "ready", mime: "image/png", bytes: 4, width: 640, height: 360 });
  /** The calls of `chat pictures`, without the command. */
  let asked: string[][] = [];
  let listed: object[] = [];
  let messages: object[] = [];
  /** A read of the bytes waits for `open`. */
  let held: Promise<void> | null = null;
  let lost = false;

  const say = (content: string) => [
    { id: "m_1", session_id: "s_1", role: "user", content: "Plot it", created_at: AT },
    { id: "m_2", session_id: "s_1", role: "assistant", content, created_at: AT },
  ];

  function open() {
    setTransport({
      async run(argv) {
        const command = argv.slice(0, 3).join(" ");
        if (command === "chat sessions list") return ok({ items: [SESSION] });
        if (command === "chat sessions show") return ok({ session: SESSION, messages });
        if (command.startsWith("chat pictures")) {
          if (lost) throw new Error("connection lost");
          const ids = argv.slice(4);
          asked.push(ids);
          if (ids.length === 0) return ok({ session_id: "s_1", pictures: listed });
          await held;
          return ok({ session_id: "s_1", pictures: ids.map((id) => ({ ...ready(id), base64: "iVBORw==" })) });
        }
        return ok({ items: [] });
      },
      stream: () => ({ done: new Promise(() => undefined), cancel: () => undefined }),
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/chat?session=s_1"]}>
          <Chat />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  beforeEach(() => {
    vi.setConfig({ testTimeout: 30_000 });
    forgetChatMemory();
    asked = [];
    listed = [ready("plot")];
    held = null;
    lost = false;
  });

  afterEach(() => {
    vi.useRealTimers();
    setTransport(null);
  });

  it("load once, and open in the viewer; one that is missing or too large says so", async () => {
    let go: () => void = () => undefined;
    held = new Promise((resolve) => (go = resolve));
    listed = [ready("plot"), { id: "big", ref: "img:big", state: "too_large" }];
    messages = say("![Drawdown](img:plot)\n\n![Too big](img:big)\n\n![Not there](img:gone)\n\n![Again](img:plot)");
    open();
    expect((await screen.findAllByRole("status", { name: "Loading the picture" })).length).toBeGreaterThan(0);
    await waitFor(() => expect(asked).toEqual([[], ["plot"]]));
    await act(async () => go());
    const picture = await screen.findByRole("img", { name: "Drawdown" });
    expect(picture).toHaveAttribute("src", "data:image/png;base64,iVBORw==");
    expect(screen.getByRole("group", { name: "Image could not load: Too big" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Image could not load: Not there" })).toBeInTheDocument();
    fireEvent.load(picture);
    fireEvent.click(screen.getByRole("button", { name: "Open picture: Drawdown" }));
    const viewer = await screen.findByRole("dialog", { name: "Picture" });
    expect(within(viewer).getByRole("img", { name: "Drawdown" })).toHaveAttribute("src", "data:image/png;base64,iVBORw==");
    expect(asked).toEqual([[], ["plot"]]);
  });

  it("are not asked again at the next read of the chat, and are after a lost connection", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    lost = true;
    messages = say("![Drawdown](img:plot)");
    open();
    expect(await screen.findByRole("group", { name: "Image could not load: Drawdown" })).toBeInTheDocument();
    lost = false;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(16_000);
    });
    // The picture that could not load offers Retry, or is there already.
    await waitFor(() => expect(screen.getByRole("img", { name: "Drawdown" })).toBeInTheDocument());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(32_000);
    });
    expect(asked).toEqual([[], ["plot"]]);
  });

  it("a picture with a web address is never loaded, and asks for nothing", async () => {
    messages = say("![Drawdown](https://example.com/plot.png)\n\n```\n![Code](img:plot)\n```");
    open();
    expect(await screen.findByText(/!\[Code\]/)).toBeInTheDocument();
    expect(document.querySelector("img[src^='http']")).toBeNull();
    expect(asked).toEqual([]);
  });
});
