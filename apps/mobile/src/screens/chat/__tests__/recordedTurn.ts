// The events of one `chat send --ndjson` as the PC writes them (Spec 29 section 5.4, Spec 30 section 11.4): a notice, two thoughts,
// tool calls that run, end and fail, a message to an agent of the PC and to a helper, then the answer. The tools were
// asked with command lines and paths, and what they said and what the agents wrote has more of them.
import type { CliEvent } from "../../../api/transport";
import type { ChatMessageRow } from "../../../design/contract/chat";

const at = (second: number) => `2026-12-27T07:56:${String(second).padStart(2, "0")}Z`;
const item = (id: string, kind: string, second: number, fields: Record<string, unknown>) => ({ id, kind, at: at(second), ...fields });

export const SECRETS = ["/home/someone", "~/notes", "C:\\Users", "src/alphas/mean_rev.py", "--limit", "npm run", "vth runs", "file://"];

export const ANSWER = "Paper is up 1.2 % and BTC/USDT led.";
export const FAILURE = "cat: /home/someone/work/none.csv: No such file";

const session = { id: "s_1", title: "Paper", harness: "claude", model: "sonnet", work: { state: "working", activity: "thinking" } };

const bodies: CliEvent[] = [
  { event: "start", call_id: "c_0123456789", command: "chat send", detached: true },
  { event: "start", session },
  { event: "notice", message: "The harness reads ~/notes/rules.md first." },
  { event: "reasoning", item: item("1", "reasoning", 1, { text: "I look at" }) },
  { event: "reasoning", item: item("1", "reasoning", 1, { text: "I look at /home/someone/work/paper.csv, then BTC/USDT." }) },
  { event: "tool", item: item("2", "tool", 2, { name: "Bash", input: "vth runs list --limit 5", output: "", state: "running" }) },
  { event: "tool", item: item("2", "tool", 2, { name: "Bash", input: "vth runs list --limit 5", output: "$ vth runs list --limit 5\nr_1  1.25  done", state: "done" }) },
  { event: "tool", item: item("3", "tool", 3, { name: "Read", input: "~/work/src/alphas/mean_rev.py", output: "C:\\Users\\someone\\a.csv\n/home/someone/work/b.csv", state: "done" }) },
  { event: "tool", item: item("4", "tool", 4, { name: "Bash", input: "cat /home/someone/work/none.csv", output: FAILURE, state: "failed" }) },
  { event: "agent", item: item("5", "agent", 5, { name: "researcher", text: "Read src/alphas/mean_rev.py and tell me the Sharpe.", state: "sent" }) },
  { event: "agent", item: item("5", "agent", 5, { name: "researcher", text: "Read src/alphas/mean_rev.py and tell me the Sharpe.", reply: "It is 1.25. See file:///home/someone/r.html.", state: "replied" }) },
  { event: "agent", item: item("6", "agent", 6, { name: "Explore", text: "Run npm run check in /home/someone/work", reply: "I ran `npm run check`: 12/12 passed.", state: "replied" }) },
  { event: "reasoning", item: item("7", "reasoning", 7, { text: "All is there." }) },
  { event: "something_new", text: "vth runs list --all" },
  { event: "delta", text: ANSWER.slice(0, 12) },
  { event: "delta", text: ANSWER.slice(12) },
];

export const MESSAGE = { id: "m_2", session_id: "s_1", role: "assistant", content: ANSWER, created_at: at(9), harness: "claude", model: "sonnet", usage: { input_tokens: 12, output_tokens: 34 } };

export const TURN: CliEvent[] = bodies.map((body, index) => ({ ...body, seq: index + 1 }));
export const RESULT = { event: "result", ok: true, seq: TURN.length + 1, data: { message: MESSAGE, session } } as CliEvent;

const last = new Map(bodies.flatMap((body) => (body.item ? [[(body.item as { id: string }).id, body.item as Record<string, unknown>]] : [])));
/** The same turn as `chat sessions show` returns it afterwards. */
export const STORED = [...last.values()].map((entry) => ({ ...entry, message_id: "m_1" }));

export const QUESTION: ChatMessageRow = { id: "m_1", role: "user", content: "Run vth runs list --limit 5 on /home/someone/work", created_at: at(0), harness: null, model: null, context: null };
export const REPLY: ChatMessageRow = { id: "m_2", role: "assistant", content: ANSWER, created_at: at(9), harness: "claude", model: "sonnet", context: null };
export const BOTS = [
  { id: "chief", name: "Chief", enabled: true },
  { id: "researcher", name: "Researcher", enabled: true },
];
export const AUTHOR = { id: "chief", name: "Chief" };
