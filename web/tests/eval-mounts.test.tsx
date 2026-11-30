import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { EvalRecord } from "../src/api/evals";
import { type Envelope, setTransport } from "../src/api/transport";
import { BotChatPane } from "../src/components/bots/BotChatPane";
import { ScheduleDetailPane } from "../src/components/schedules/ScheduleDetailPane";
import { Alphas } from "../src/pages/Alphas";
import { Chat } from "../src/pages/Chat";
import { FIXTURE_BOT_ANALYST } from "./fixtures/bots";
import { FIXTURE_RUN, FIXTURE_SCHEDULE_DETAIL } from "./fixtures/schedules";

const ok = <T,>(data: T, schema = "vt.ok.v1"): Envelope => ({ ok: true, schema, data });

const SESSION = {
  id: "s_1",
  harness: "claude",
  model: "m1",
  conversation_id: null,
  title: "Probe chat",
  created_at: "2026-11-30T00:00:00Z",
  updated_at: "2026-11-30T00:00:00Z",
  message_count: 4,
  bot_id: null,
  schedule_id: null,
};

const MESSAGES = [
  { id: "m_u1", session_id: "s_1", role: "user", content: "first question", created_at: "2026-11-30T00:01:00Z" },
  { id: "m_a1", session_id: "s_1", role: "assistant", content: "first answer", created_at: "2026-11-30T00:02:00Z" },
  { id: "m_u2", session_id: "s_1", role: "user", content: "edit the probe", created_at: "2026-11-30T00:03:00Z" },
  { id: "m_a2", session_id: "s_1", role: "assistant", content: "probe edited", created_at: "2026-11-30T00:04:00Z" },
];

const RECORD: EvalRecord = {
  id: "r1",
  turn_id: "t".repeat(32),
  session_id: "s_1",
  message_id: "m_a2",
  bot_id: null,
  schedule_id: null,
  origin: "local",
  file: "probe.py",
  alpha: "probe",
  change: "changed",
  state: "done",
  reason: null,
  benchmark: { run_id: "r_bench", dataset: "sample_panel", profile: "binance_spot" },
  check: { ok: true, causal: true, prefix_status: "pass", lookback_status: "pass", message: null },
  before: { sharpe_ratio: 1, cagr: 0.1, max_drawdown: -0.2, win_rate: 0.5, turnover: 10 },
  after: { sharpe_ratio: 1.2, cagr: 0.12, max_drawdown: -0.1, win_rate: 0.6, turnover: 11 },
  created_at: "2026-11-30T00:04:01.000000Z",
  started_at: null,
  finished_at: null,
};

const runs: string[][] = [];

function backend(extra: (argv: string[]) => Envelope | undefined = () => undefined) {
  setTransport({
    async run(argv) {
      runs.push(argv);
      const found = extra(argv);
      if (found) return found;
      const [a, b, c] = argv;
      if (a === "alphas" && b === "evals") return ok({ enabled: true, evals: [RECORD] }, "vt.alphas.evals.v1");
      if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [SESSION] });
      if (a === "chat" && b === "sessions" && c === "show") return ok({ session: SESSION, messages: MESSAGES });
      if (a === "chat" && b === "harnesses") return ok({ items: [] });
      if (a === "bots" && b === "list") return ok({ items: [] });
      return ok({});
    },
    stream() {
      return { cancel() {}, done: Promise.resolve(ok({})) };
    },
  });
}

function renderAt(node: React.ReactNode, entry = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[entry]}>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

/** The card follows the reply it evaluates and comes before the next message. */
function expectUnderReply(card: HTMLElement) {
  const reply = screen.getByText("probe edited");
  expect(reply.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const first = screen.getByText("first answer");
  expect(card.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
  expect(screen.queryByTestId("eval-card-m_a1")).toBeNull();
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  runs.length = 0;
  setTransport(null);
});

describe("Eval Delta card mounts", () => {
  it("Chat shows the card under the reply with the same message_id", async () => {
    backend();
    renderAt(<Chat />);
    const rail = await screen.findByTestId("chat-sessions-rail");
    fireEvent.click(await within(rail).findByText("Probe chat"));
    const card = await screen.findByTestId("eval-card-m_a2");
    expectUnderReply(card);
    expect(within(card).getByTestId("eval-causal")).toHaveTextContent("PASS");
    expect(runs).toContainEqual(["alphas", "evals", "--session", "s_1"]);
  });

  it("BotChatPane shows the card under the right reply", async () => {
    backend();
    renderAt(<BotChatPane bot={FIXTURE_BOT_ANALYST} />, "/bots/analyst?tab=chat&session=s_1");
    const card = await screen.findByTestId("eval-card-m_a2");
    expectUnderReply(card);
  });

  it("a session without records shows no card", async () => {
    backend((argv) => (argv[0] === "alphas" ? ok({ enabled: false, evals: [] }) : undefined));
    renderAt(<BotChatPane bot={FIXTURE_BOT_ANALYST} />, "/bots/analyst?tab=chat&session=s_1");
    await screen.findByText("probe edited");
    await waitFor(() => expect(runs).toContainEqual(["alphas", "evals", "--session", "s_1"]));
    expect(screen.queryByTestId("eval-card-m_a2")).toBeNull();
  });

  it("the run history of a schedule has an Eval column with the state and badge", async () => {
    const run = { ...FIXTURE_RUN, status: "ok" as const, error: null, session_id: "s_1", message_id: "m_a2" };
    backend((argv) => {
      if (argv[0] === "bots" && argv[2] === "show") return ok(FIXTURE_SCHEDULE_DETAIL);
      if (argv[0] === "bots" && argv[2] === "runs") return ok({ bot_id: "scout", schedule_id: "hourly-scan", items: [run], total: 1 });
      return undefined;
    });
    renderAt(<ScheduleDetailPane bot="scout" scheduleId="hourly-scan" onClose={() => {}} />);
    const row = await screen.findByTestId(`run-row-${run.run_id}`);
    expect(screen.getByRole("columnheader", { name: "Eval" })).toBeInTheDocument();
    await waitFor(() => expect(within(row).getByTestId("eval-state")).toHaveTextContent("done"));
    expect(within(row).getByTestId("eval-causal")).toHaveTextContent("PASS");
    expect(within(row).getByText("probe")).toBeInTheDocument();
  });

  it("the switch on Alphas is off by default, sends auto-eval on and shows the answer", async () => {
    let enabled = false;
    backend((argv) => {
      if (argv[0] === "alphas" && argv[1] === "library") return ok({ items: [] });
      if (argv[0] === "alphas" && argv[1] === "auto-eval") {
        if (argv[2] === "on") enabled = true;
        if (argv[2] === "off") enabled = false;
        return ok({ enabled }, "vt.alphas.auto_eval.v1");
      }
      return undefined;
    });
    renderAt(<Alphas />, "/alphas");
    const box = await screen.findByRole("checkbox", { name: "Auto-eval alpha changes" });
    await waitFor(() => expect(box).toBeEnabled());
    expect(box).not.toBeChecked();
    expect(screen.getByTestId("auto-eval-state")).toHaveTextContent("off");
    expect(screen.getByText("Evaluating runs the alpha code an AI changed, as you, on this computer.")).toBeInTheDocument();
    fireEvent.click(box);
    await waitFor(() => expect(screen.getByTestId("auto-eval-state")).toHaveTextContent("on"));
    expect(runs).toContainEqual(["alphas", "auto-eval", "on"]);
    expect(box).toBeChecked();
  });

  it("the switch shows a refusal and stays off", async () => {
    backend((argv) => {
      if (argv[0] === "alphas" && argv[1] === "library") return ok({ items: [] });
      if (argv[0] === "alphas" && argv[1] === "auto-eval" && argv[2] === "on") {
        return { ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "only a person turns evaluation on" } };
      }
      if (argv[0] === "alphas" && argv[1] === "auto-eval") return ok({ enabled: false });
      return undefined;
    });
    renderAt(<Alphas />, "/alphas");
    const box = await screen.findByRole("checkbox", { name: "Auto-eval alpha changes" });
    await waitFor(() => expect(box).toBeEnabled());
    fireEvent.click(box);
    expect(await screen.findByTestId("auto-eval-error")).toHaveTextContent("only a person turns evaluation on");
    expect(screen.getByTestId("auto-eval-state")).toHaveTextContent("off");
  });
});
