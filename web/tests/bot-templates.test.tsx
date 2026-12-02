import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { botFromTemplateArgv, proposeBotId } from "../src/api/dock";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { NewBotFromTemplateDialog } from "../src/components/dock/NewBotFromTemplateDialog";
import { FIXTURE_BOT_ANALYST, FIXTURE_FATHER } from "./fixtures/bots";

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const TEMPLATES = [
  { id: "quant-researcher", version: 1, name: "Quant Researcher", description: "Finds and tunes alphas.", skills: ["alpha-ideas", "explain-run"] },
  { id: "backtester", version: 1, name: "Backtester", description: "Runs backtests.", skills: ["run-backtest"] },
];
let calls: string[][] = [];
let existing = [FIXTURE_FATHER, FIXTURE_BOT_ANALYST];

function transport(): Transport {
  return {
    async run(argv) {
      calls.push(argv);
      const [a, b, c] = argv;
      if (a === "bots" && b === "templates" && c === "list") return ok({ items: TEMPLATES, total: 2 });
      if (a === "bots" && b === "list") return ok({ items: existing, total: existing.length });
      if (a === "chat" && b === "harnesses") return ok({ items: [] });
      if (a === "bots" && b === "create") return ok(FIXTURE_BOT_ANALYST);
      return ok({});
    },
    stream() {
      throw new Error("no stream");
    },
  };
}

function open(onCreated = vi.fn(), onClose = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <NewBotFromTemplateDialog onClose={onClose} onCreated={onCreated} />
    </QueryClientProvider>,
  );
  return { onCreated, onClose };
}

beforeEach(() => {
  calls = [];
  existing = [FIXTURE_FATHER, FIXTURE_BOT_ANALYST];
  setTransport(transport());
});
afterEach(() => setTransport(null));

describe("proposeBotId and the argv", () => {
  it("proposes the template id, then <tid>-2, <tid>-3 while it is taken", () => {
    expect(proposeBotId("backtester", new Set())).toBe("backtester");
    expect(proposeBotId("backtester", new Set(["backtester"]))).toBe("backtester-2");
    expect(proposeBotId("backtester", new Set(["backtester", "backtester-2"]))).toBe("backtester-3");
  });

  it("sends only the options that are given", () => {
    expect(botFromTemplateArgv({ id: "qr-e2e", template: "quant-researcher" })).toEqual(["bots", "create", "qr-e2e", "--template", "quant-researcher"]);
    expect(botFromTemplateArgv({ id: "qr", template: "quant-researcher", harness: "claude", name: "QR" })).toEqual([
      "bots", "create", "qr", "--template", "quant-researcher", "--name", "QR", "--harness", "claude",
    ]);
  });
});

describe("NewBotFromTemplateDialog", () => {
  it("shows a card for each item of bots templates list", async () => {
    open();
    expect(await screen.findByRole("radio", { name: /Quant Researcher/ })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Backtester/ })).toBeInTheDocument();
    expect(calls.some((c) => c.join(" ") === "bots templates list")).toBe(true);
  });

  it("proposes the template id, and <tid>-2 when it is taken", async () => {
    existing = [FIXTURE_FATHER, { ...FIXTURE_BOT_ANALYST, id: "backtester" }];
    open();
    fireEvent.click(await screen.findByRole("radio", { name: /Backtester/ }));
    await waitFor(() => expect(screen.getByLabelText("Bot id")).toHaveValue("backtester-2"));
  });

  it("checks the id with validateBotId and refuses an id that exists", async () => {
    open();
    fireEvent.click(await screen.findByRole("radio", { name: /Quant Researcher/ }));
    const id = await screen.findByLabelText("Bot id");
    fireEvent.change(id, { target: { value: "Bad_ID" } });
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create bot" })).toBeDisabled();
    fireEvent.change(id, { target: { value: "analyst" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("already exists");
    expect(screen.getByRole("button", { name: "Create bot" })).toBeDisabled();
  });

  it("Create runs bots create <id> --template <tid> --harness … and reports the id", async () => {
    const { onCreated, onClose } = open();
    fireEvent.click(await screen.findByRole("radio", { name: /Quant Researcher/ }));
    const id = await screen.findByLabelText("Bot id");
    fireEvent.change(id, { target: { value: "qr-e2e" } });
    fireEvent.click(screen.getByRole("button", { name: "Create bot" }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith("qr-e2e"));
    expect(onClose).toHaveBeenCalled();
    expect(calls.find((c) => c[1] === "create")).toEqual(["bots", "create", "qr-e2e", "--template", "quant-researcher"]);
  });
});
