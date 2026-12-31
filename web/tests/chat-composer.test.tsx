import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";
import { Chat, forgetChatMemory } from "../src/pages/Chat";

// The composer of Chat (UX11-39) through the page and a fake PC: Attach, drop and paste upload with `chat files add`
// and the message names them with `--file`; the errors of a file; the follow-ups that wait (queue, edit, Stop pauses,
// Resume, Send now); the `@` menu; the model popover's search; the usage ring; the Page context switch; a `/` command
// answered with a chip.

interface PendingStream {
  argv: string[];
  emit: (e: CliEvent) => void;
  finish: (e: Envelope) => void;
}

const runs: { argv: string[]; stdin?: string | undefined }[] = [];
const streams: PendingStream[] = [];
/** What `chat files add` answers for a name, by name; unset stores it. */
let refuse: Record<string, { code: string; message: string }> = {};
/** What `chat harnesses list` has. */
let harnesses: object[] = [];
/** The messages `chat sessions show` has. */
let stored: object[] = [];

const CHAT = {
  id: "s_1",
  harness: "claude",
  model: "m1",
  reasoning: null,
  conversation_id: null,
  title: "Morning check",
  created_at: "2026-11-30T09:00:00Z",
  updated_at: "2026-11-30T09:30:00Z",
  message_count: 0,
  bot_id: null,
  schedule_id: null,
  home: false,
};
const HARNESS = { name: "claude", display_name: "Claude", status: "ready", detected: true, path: "/bin/claude", version: "1", enabled: true, default_model: "m1", extra_args: [], login_hint: null, last_turn: null };

function transport(): Transport {
  return {
    async run(argv, stdin) {
      runs.push({ argv, stdin });
      const [a, b, c] = argv;
      if (a === "bots" && b === "list") return { ok: true, schema: "vt.bots.list.v1", data: { items: [{ id: "researcher", name: "Researcher", enabled: true }] } };
      if (a === "remote" && b === "status") return { ok: true, schema: "vt.remote.status.v1", data: { running: false, server: null } };
      if (a === "runs" && b === "list") return { ok: true, schema: "vt.runs.list.v1", data: { total: 1, page: 1, page_size: 5, items: [{ id: "r_67341871", alpha: "mom_demo", dataset: "sample_panel", kind: "backtest" }] } };
      if (a === "data" && b === "list") return { ok: true, schema: "vt.data.list.v1", data: { items: [] } };
      if (a === "chat" && b === "harnesses") return { ok: true, schema: "vt.chat.harnesses.v1", data: { items: harnesses } };
      if (a === "chat" && b === "models") {
        const items = [
          { id: "m1", name: "Sonnet", description: "Balanced", is_default: true, context_window: 200_000 },
          { id: "m2", name: "Haiku", description: "Fast", is_default: false, context_window: 200_000 },
        ];
        return { ok: true, schema: "vt.chat.models.v1", data: { harness: "claude", items, source: "static" } };
      }
      if (a === "chat" && b === "reasoning") return { ok: true, schema: "vt.chat.reasoning.v1", data: { harness: "claude", items: ["low", "high"], source: "static" } };
      if (a === "chat" && b === "sessions" && c === "list") return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: [CHAT] } };
      if (a === "chat" && b === "sessions" && c === "show") return { ok: true, schema: "vt.chat.sessions.show.v1", data: { session: CHAT, messages: stored } };
      if (a === "chat" && b === "files" && c === "add") {
        const name = argv[argv.indexOf("--name") + 1] ?? "";
        const refused = refuse[name];
        if (refused) return { ok: false, schema: "vt.error.v1", error: refused };
        const file = { name, kind: "image", mime: "image/png", bytes: 4, sha256: "x" };
        return { ok: true, schema: "vt.chat.files.add.v1", data: { session_id: "s_1", added: true, file, files: [file] } };
      }
      return { ok: true, schema: "vt.ok.v1", data: {} };
    },
    stream(argv, onEvent) {
      let finish: (e: Envelope) => void = () => {};
      const done = new Promise<Envelope>((resolve) => {
        finish = resolve;
      });
      streams.push({ argv, emit: onEvent, finish });
      return {
        done,
        cancel() {
          onEvent({ event: "cancelled" });
          finish({ ok: false, schema: "vt.error.v1", error: { code: "CANCELLED", message: "cancelled" } });
        },
      };
    },
  };
}

function Where() {
  const location = useLocation();
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

function renderChat(at = "/chat?session=s_1") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[at]}>
        <Chat />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const box = () => screen.findByRole("textbox", { name: "Message" });
const png = (name = "chart.png") => new File([new Uint8Array([137, 80, 78, 71])], name, { type: "image/png" });
/** The end of a turn: the PC stores the answer and sends it with the usage. */
function reply(id: string, usage: object | null = null): Envelope {
  const message = { id, session_id: "s_1", role: "assistant", content: "ok", created_at: "2026-11-30T09:31:00Z" };
  stored = [...stored, message];
  return { ok: true, schema: "vt.chat.send.v1", data: { session: CHAT, message, usage } };
}
const adds = () => runs.filter((entry) => entry.argv.slice(0, 3).join(" ") === "chat files add");

async function typeText(text: string) {
  const field = await box();
  await waitFor(() => expect(field).toBeEnabled());
  fireEvent.change(field, { target: { value: text } });
}

/** Picks files with Attach > Upload a file: the browser's chooser is the hidden file input. */
function upload(...files: File[]) {
  const input = document.querySelector<HTMLInputElement>('input[type="file"]');
  if (!input) {
    throw new Error("no file input");
  }
  fireEvent.change(input, { target: { files } });
}

beforeEach(() => {
  forgetChatMemory();
  refuse = {};
  stored = [];
  harnesses = [HARNESS, { ...HARNESS, name: "devin", display_name: "Devin", status: "detected", login_hint: "devin login" }];
  setTransport(transport());
});

afterEach(() => {
  runs.length = 0;
  streams.length = 0;
  setTransport(null);
});

describe("attaching files", () => {
  it("Attach offers Upload a file first, then the runs", async () => {
    renderChat();
    await box();
    fireEvent.click(screen.getByRole("button", { name: "Attach" }));
    expect(await screen.findByText("Upload a file")).toBeInTheDocument();
    expect(await screen.findByText("r_67341871")).toBeInTheDocument();
  });

  it("uploads a picked file with chat files add in base64, and the message names it with --file", async () => {
    renderChat();
    await typeText("What went wrong in");
    upload(png());
    await waitFor(() => expect(adds()).toHaveLength(1));
    expect(adds()[0]).toEqual({ argv: ["chat", "files", "add", "--name", "chart.png", "--base64", "--", "s_1", "-"], stdin: "iVBORw==" });
    const tile = await screen.findByRole("group", { name: "File 1: chart.png" });
    await waitFor(() => expect(within(tile).getByText("4 B")).toBeInTheDocument());
    expect(await box()).toHaveValue("What went wrong in Image #1 ");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--file", "chart.png", "--", "s_1", "What went wrong in Image #1"]);
    // the tiles go with the message
    expect(screen.queryByRole("group", { name: "File 1: chart.png" })).toBeNull();
  });

  it("takes a pasted picture and a dropped file", async () => {
    renderChat();
    const field = await box();
    await waitFor(() => expect(field).toBeEnabled());
    fireEvent.paste(field, { clipboardData: { files: [png("image.png")], getData: () => "" } });
    await screen.findByRole("group", { name: "File 1: image.png" });
    fireEvent.drop(document, { dataTransfer: { files: [new File(["a,b\n1,2\n"], "bars.csv", { type: "text/csv" })], types: ["Files"] } });
    await screen.findByRole("group", { name: "File 2: bars.csv" });
    await waitFor(() => expect(adds().map((entry) => entry.argv[4])).toEqual(["image.png", "bars.csv"]));
    expect(field).toHaveValue("Image #1 File #2 ");
  });

  it("refuses a file of another type with what to do, and uploads nothing for it", async () => {
    renderChat();
    await typeText("logo");
    upload(new File(["<svg/>"], "logo.svg", { type: "image/svg+xml" }));
    const tile = await screen.findByRole("group", { name: "File 1: logo.svg" });
    expect(within(tile).getByText("Type not supported")).toBeInTheDocument();
    expect(within(tile).getByText("Use an image, PDF, CSV or text file")).toBeInTheDocument();
    expect(within(tile).queryByRole("button", { name: "Retry" })).toBeNull();
    expect(adds()).toHaveLength(0);
    fireEvent.click(within(tile).getByRole("button", { name: "Remove logo.svg" }));
    expect(screen.queryByRole("group", { name: "File 1: logo.svg" })).toBeNull();
  });

  it("shows an upload that failed with Retry, which uploads it again", async () => {
    refuse = { "chart.png": { code: "NETWORK", message: "Cannot reach the PC." } };
    renderChat();
    await typeText("see");
    upload(png());
    const tile = await screen.findByRole("group", { name: "File 1: chart.png" });
    expect(await within(tile).findByText("Cannot reach the PC.")).toBeInTheDocument();
    refuse = {};
    fireEvent.click(within(tile).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(adds()).toHaveLength(2));
    await waitFor(() => expect(within(tile).getByText("4 B")).toBeInTheDocument());
  });

  it("names a file again when the chat holds that name with other bytes", async () => {
    refuse = { "image.png": { code: "CHAT_FILE_EXISTS", message: "exists" } };
    renderChat();
    await typeText("again");
    upload(png("image.png"));
    await waitFor(() => expect(adds().map((entry) => entry.argv[4])).toEqual(["image.png", "image-2.png"]));
    fireEvent.click(await screen.findByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toContain("image-2.png");
  });

  it("says the chat is full when the PC holds 10 files", async () => {
    refuse = { "chart.png": { code: "CHAT_FILE_LIMIT", message: "limit" } };
    renderChat();
    await typeText("one more");
    upload(png());
    expect(await screen.findByText("This chat has 10 files already")).toBeInTheDocument();
  });
});

describe("the follow-ups that wait", () => {
  async function busy() {
    renderChat();
    await typeText("first");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(1));
  }

  it("queues what is typed while the agent answers and sends it when the turn ends", async () => {
    await busy();
    await typeText("second");
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    expect(await screen.findByRole("heading", { name: "Queued follow-ups (1)" })).toBeInTheDocument();
    expect(await box()).toHaveValue("");
    await act(async () => streams[0]!.finish(reply("m_r1")));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv).toEqual(["chat", "send", "--", "s_1", "second"]);
    expect(screen.queryByRole("heading", { name: /Queued follow-ups/ })).toBeNull();
  });

  it("keeps what is being typed when a queued follow-up goes", async () => {
    await busy();
    await typeText("second");
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    await typeText("third, still writing");
    await act(async () => streams[0]!.finish(reply("m_r1")));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(await box()).toHaveValue("third, still writing");
  });

  it("edits a follow-up before it goes", async () => {
    await busy();
    await typeText("secnd");
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    const queue = (await screen.findByRole("heading", { name: "Queued follow-ups (1)" })).closest("section") as HTMLElement;
    fireEvent.click(within(queue).getByRole("button", { name: /Edit/ }));
    const field = within(queue).getByRole("textbox");
    fireEvent.change(field, { target: { value: "second" } });
    fireEvent.keyDown(field, { key: "Enter" });
    await act(async () => streams[0]!.finish(reply("m_r1")));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv.at(-1)).toBe("second");
  });

  it("Stop pauses the queue; Resume sends the first", async () => {
    await busy();
    await typeText("second");
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(await screen.findByText("Paused: Send now or Resume")).toBeInTheDocument();
    expect(streams).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv.at(-1)).toBe("second");
  });

  it("Send now stops the turn that runs and sends that follow-up", async () => {
    await busy();
    await typeText("second");
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    await typeText("third");
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    const queue = (await screen.findByRole("heading", { name: "Queued follow-ups (2)" })).closest("section") as HTMLElement;
    fireEvent.click(within(queue).getAllByRole("button", { name: /Send now/ })[1]!);
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv.at(-1)).toBe("third");
    expect(within(queue).getByText("second")).toBeInTheDocument();
  });
});

describe("the @ menu", () => {
  it("lists the agents and the runs; an agent goes in the text, a run goes with the message", async () => {
    renderChat();
    await typeText("Please ask @re");
    const list = await screen.findByRole("listbox", { name: "Mention" });
    fireEvent.click(within(list).getByText("Researcher"));
    expect(await box()).toHaveValue("Please ask @researcher ");
    await typeText("Look at @r_6");
    fireEvent.click(within(await screen.findByRole("listbox", { name: "Mention" })).getByText("r_67341871"));
    expect(await box()).toHaveValue("Look at ");
    expect(await screen.findByRole("group", { name: "File 1: r_67341871" })).toBeInTheDocument();
  });

  it("says when nothing matches", async () => {
    renderChat();
    await typeText("@zebra");
    expect(await screen.findByText("No agent, run or dataset matches")).toBeInTheDocument();
  });
});

describe("the model popover", () => {
  it("searches the models of the harness and sets the effort", async () => {
    renderChat();
    await box();
    const chip = await screen.findByTitle("Model and reasoning level");
    await waitFor(() => expect(chip).toHaveTextContent("Sonnet"));
    fireEvent.click(chip);
    const popup = screen.getByRole("dialog", { name: "Model and reasoning level" });
    fireEvent.change(within(popup).getByRole("combobox", { name: "Search models" }), { target: { value: "fast" } });
    expect(within(popup).getAllByRole("option").map((option) => option.textContent)).toEqual(["HaikuFast"]);
    fireEvent.change(within(popup).getByRole("combobox", { name: "Search models" }), { target: { value: "zebra" } });
    expect(within(popup).getByText("No match")).toBeInTheDocument();
    fireEvent.change(within(popup).getByRole("combobox", { name: "Search models" }), { target: { value: "" } });
    await waitFor(() => expect(within(popup).getByRole("radiogroup")).toBeInTheDocument());
    fireEvent.click(within(popup).getByRole("radio", { name: "High" }));
    expect(chip).toHaveTextContent("Sonnet High");
    await typeText("go");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--reasoning", "high", "--", "s_1", "go"]);
  });
});

describe("the usage ring and the page context", () => {
  it("draws how much of the model's window the last turn used", async () => {
    renderChat();
    await typeText("count");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(screen.queryByRole("button", { name: /Context used/ })).toBeNull();
    await act(async () => streams[0]!.finish(reply("m_r1", { input_tokens: 54_000, output_tokens: 500 })));
    expect((await screen.findAllByRole("button", { name: "Context used: 54.5k of 200k tokens used" })).length).toBeGreaterThan(0);
  });

  it("sends the open page only once its switch is on, and never prints it", async () => {
    renderChat("/chat?session=s_1&context=%2Fresearch%2Fruns%2Fr_67341871");
    await box();
    const toggle = () => screen.getByRole("switch", { name: "Page context" });
    expect(toggle()).toHaveAttribute("aria-checked", "false");
    await typeText("without it");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--", "s_1", "without it"]);
    await act(async () => streams[0]!.finish(reply("m_p1")));
    fireEvent.click(toggle());
    expect(toggle()).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("The open page is sent in the background, not shown here.")).toBeInTheDocument();
    await typeText("with it");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv).toEqual(["chat", "send", "--context-url", "/research/runs/r_67341871", "--", "s_1", "with it"]);
    expect(within(screen.getByRole("log")).queryByText(/r_67341871/)).toBeNull();
  });

  it("has a switch that waits where there is no page", async () => {
    renderChat();
    await box();
    expect(screen.getByRole("switch", { name: "Page context" })).toBeDisabled();
  });

  it("a run picked for the message takes the place of the open page", async () => {
    renderChat("/chat?session=s_1&context=%2Fpaper");
    await box();
    fireEvent.click(screen.getByRole("switch", { name: "Page context" }));
    fireEvent.click(screen.getByRole("button", { name: "Attach" }));
    fireEvent.click(await screen.findByText("r_67341871"));
    expect(screen.getByRole("switch", { name: "Page context" })).toHaveAttribute("aria-checked", "false");
    await typeText("this one");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--context-url", "/research/runs/r_67341871", "--", "s_1", "this one"]);
  });
});

describe("the harness menu", () => {
  it("is titled for this chat, and one that cannot be picked says why", async () => {
    renderChat();
    await box();
    fireEvent.click(await screen.findByRole("button", { name: "Harness: Claude. Switch harness for this chat" }));
    const menu = await screen.findByRole("menu", { name: "Switch harness for this chat" });
    expect(within(menu).getByRole("menuitemradio", { name: /Claude/ })).toHaveAttribute("aria-checked", "true");
    expect(within(menu).getByRole("menuitemradio", { name: /Devin/ })).toHaveAttribute("aria-disabled", "true");
    expect(within(menu).getByText("Sign-in needed")).toBeInTheDocument();
  });

  it("the model chip waits while no harness is known", async () => {
    harnesses = [];
    renderChat();
    await box();
    const chip = await screen.findByTitle("Model and reasoning level");
    expect(chip).toHaveTextContent("Loading models");
    expect(chip).toBeDisabled();
  });
});

describe("a command of the / menu", () => {
  it("is a row of the transcript: a chip of the line it ran beside what it did", async () => {
    renderChat();
    await typeText("/clear");
    // the `/` menu is open: the text is its combobox
    const field = screen.getByLabelText("Message");
    fireEvent.keyDown(field, { key: "Enter" });
    const said = await within(await screen.findByRole("log")).findByText("View cleared. The history is kept: the rows are only hidden here.");
    expect(within(said.parentElement as HTMLElement).getByText("/clear")).toBeInTheDocument();
    expect(field).toHaveValue("");
  });
});
