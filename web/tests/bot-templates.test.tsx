import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { botFromTemplateArgv } from "../src/api/dock";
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

describe("the argv", () => {
  it("names no id: the command makes it from the name, and only the options that are given are sent", () => {
    expect(botFromTemplateArgv({ template: "quant-researcher" })).toEqual(["bots", "create", "--template", "quant-researcher"]);
    expect(botFromTemplateArgv({ template: "quant-researcher", harness: "claude", name: "QR" })).toEqual([
      "bots", "create", "--template", "quant-researcher", "--name", "QR", "--harness", "claude",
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

  it("draws its loading part with its name while the templates come", async () => {
    open();
    expect(screen.getByLabelText("Loading the choices")).toHaveAttribute("role", "status");
    expect(await screen.findByRole("radio", { name: /Quant Researcher/ })).toBeInTheDocument();
  });

  it("asks for no id, and picks the first card until another is picked", async () => {
    open();
    expect(await screen.findByRole("radio", { name: /Quant Researcher/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByLabelText("Bot id")).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/^id$/i)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /Backtester/ }));
    expect(screen.getByRole("radio", { name: /Backtester/ })).toHaveAttribute("aria-checked", "true");
  });

  it("Create sends no id, and reports the id the command made", async () => {
    const { onCreated, onClose } = open();
    fireEvent.click(await screen.findByRole("radio", { name: /Quant Researcher/ }));
    fireEvent.click(screen.getByRole("button", { name: /Create/ }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith("analyst"));
    expect(onClose).toHaveBeenCalled();
    expect(calls.find((c) => c[1] === "create")).toEqual(["bots", "create", "--template", "quant-researcher"]);
  });

  it("sends the name that was typed, and keeps Create from a second press while it runs", async () => {
    open();
    fireEvent.click(await screen.findByRole("radio", { name: /Backtester/ }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Nightly tests" } });
    const create = screen.getByRole("button", { name: /Create/ });
    fireEvent.click(create);
    fireEvent.click(create);
    await waitFor(() => expect(calls.filter((c) => c[1] === "create")).toHaveLength(1));
    expect(calls.find((c) => c[1] === "create")).toEqual(["bots", "create", "--template", "backtester", "--name", "Nightly tests"]);
  });
});
