// The agents: a chat with one, and what a phone may set up of them (Spec 30 section 4.1, D-150).
import { argv } from "../src/api/argv";
import { unwrap } from "../src/api/errors";
import type { CliEvent, Envelope } from "../src/api/transport";
import type { BotsList, ChatSession, SendResult } from "../src/api/types";
import { requestId } from "../src/api/requestId";
import { ApiError } from "../src/design/contract/common";
import { createAgentsClient } from "../src/screens/agents/client";
import { createSchedulesClient } from "../src/screens/schedules/client";
import { check, expectRefused, milestone, type Phone, type TwoComputers } from "./client";

export async function agentSteps({ transport, chatText }: Phone, e2eBot: string): Promise<void> {
  const botsEnvelope = (await transport.run(argv.botsList())) as Envelope<BotsList>;
  const botsData = unwrap(botsEnvelope);
  check(
    botsData.items.some((b) => b.id === e2eBot),
    `bots list does not contain ${e2eBot}`
  );
  milestone("bots: list ok", { bot: e2eBot });

  const botChatEvents: CliEvent[] = [];
  const botHandle = transport.stream(
    argv.chatSendBotNew(e2eBot, `${chatText} to ${e2eBot}`),
    (event) => {
      botChatEvents.push(event);
    }
  );
  const botCallId = await botHandle.callId;
  check(botCallId !== null, "bot chat send had no call id");
  const botEnvelope = await botHandle.done;
  check(botEnvelope.ok, "bot chat send failed");
  const resultEvent = botChatEvents.find((event) => event.event === "result");
  check(resultEvent !== undefined, "bot chat send streamed no result event");
  const botSendResult = unwrap(botEnvelope) as SendResult;
  check(
    botSendResult.session?.bot_id === e2eBot,
    `expected session.bot_id to be ${e2eBot}, got ${botSendResult.session?.bot_id}`
  );
  milestone(`bots: chat with ${e2eBot} ok`, {
    bot: e2eBot,
    call_id: botCallId,
    session_id: botSendResult.session?.id,
  });

  // The Bot screen's argv (Spec 31 section 9.2): the sessions are in `data.items`.
  const sessionsEnvelope = (await transport.run(
    argv.chatSessionsList(50, e2eBot)
  )) as Envelope<{ items?: unknown }>;
  const sessionsData = unwrap(sessionsEnvelope);
  check(
    Array.isArray(sessionsData.items),
    "chat sessions list --bot returned no data.items array"
  );
  const sessionItems = sessionsData.items as ChatSession[];
  check(
    sessionItems.some((s) => s.id === botSendResult.session?.id && s.bot_id === e2eBot),
    `chat sessions list --bot ${e2eBot} does not hold the new session`
  );
  milestone("bots: sessions list ok", {
    bot: e2eBot,
    total: sessionItems.length,
    session_id: botSendResult.session?.id,
  });

  // Setting up an agent (Spec 30 section 4.1, D-150), with the calls of the app's own pages: made, renamed, given a
  // schedule and put in the trash.
  const agents = createAgentsClient(transport);
  const schedules = createSchedulesClient(transport);
  const made = await agents.create(
    { name: "Phone helper", description: "Helps the phone.", template: null, harness: null, model: null, level: null },
    requestId()
  );
  milestone("bots: create ok", { id: made.id });
  const renamed = await agents.edit(made.id, { name: "Phone scout" }, requestId());
  check(renamed.id === made.id && renamed.name === "Phone scout", "bots edit kept the old name");
  milestone("bots: edit ok", { id: renamed.id });
  const off = await agents.turn(made.id, false, requestId());
  const on = await agents.turn(made.id, true, requestId());
  check(!off.enabled && on.enabled, "the agent was not turned off and on");
  const hourly = { name: "Phone scan", task: "- Look at the market.\n", when: { every: "1h" }, paused: true };
  await schedules.add({ ...hourly, agent: made.id }, requestId());
  const page = await agents.page(made.id);
  check(page.agent.name === "Phone scout" && page.schedules.length === 1, "the agent's page does not show its schedule");
  milestone("bots: page ok", { id: made.id, schedules: page.schedules.length });
  const purge = await expectRefused(transport, ["bots", "delete", "--purge", "--", made.id]);
  check(purge.status === 403 && purge.details.reason === "option", "--purge was not refused");
  milestone("bots: purge refused (403)", { status: purge.status, kind: purge.kind });
  await agents.remove(made.id, requestId());
  const left = await agents.roster();
  check(!left.some((bot) => bot.id === made.id), "the deleted agent is still listed");
  milestone("bots: delete ok", { id: made.id });
  const enable = await expectRefused(transport, ["connectors", "enable", "--", "fake:main"]);
  milestone("connectors: enable refused (403)", { status: enable.status, kind: enable.kind });

  const before = await schedules.list();
  const ownOf = (list: typeof before) => list.items.filter((item) => item.bot_id === e2eBot);
  check(!before.items.some((item) => item.bot_id === made.id), "a schedule of the deleted agent is still listed");
  milestone("schedules: list ok", { bot: e2eBot, total: ownOf(before).length });

  // The soul is saved over the version that was read, and over no other one.
  const soul = "- An agent of the phone run.\n";
  const first = await agents.soul(e2eBot);
  await agents.saveSoul(e2eBot, soul, first.sha256, requestId());
  const read = await agents.soul(e2eBot);
  check(read.text === soul, "the soul is not the one that was sent");
  const conflict = await agents.saveSoul(e2eBot, "- Another one.\n", first.sha256, requestId()).then(
    () => null,
    (error: unknown) => (error instanceof ApiError ? error.view.code : String(error))
  );
  check(conflict === "BOT_CONFLICT", `a soul over an older version was answered with ${conflict}`);
  check((await agents.soul(e2eBot)).text === soul, "a refused soul was written");
  milestone("soul: set ok", { bot: e2eBot });

  const preview = await schedules.preview(hourly.when);
  check(preview.next_runs.length === 5, "bots schedules preview did not give 5 times");
  milestone("schedules: preview ok", { runs: preview.next_runs.length });

  const added = await schedules.add({ ...hourly, agent: e2eBot }, "e2e-schedule-add");
  const after = await schedules.list();
  check(ownOf(after).length === ownOf(before).length + 1, "the added schedule is not in the list");
  milestone("schedules: add ok", { bot: e2eBot, id: added.id });

  const command = await expectRefused(
    transport,
    ["bots", "schedules", "add", "--name", "Phone scan", "--paused", "--every", "1h", "--command", "login", "--", e2eBot, "-"],
    { stdin: hourly.task }
  );
  check(command.details.reason === "option", "--command was refused differently");
  milestone("schedules: command refused (403)", { status: command.status, kind: command.kind });
  const removal = await expectRefused(transport, ["bots", "schedules", "delete", "--", e2eBot, added.id]);
  milestone("schedules: delete refused (403)", { status: removal.status, kind: removal.kind });
}

// Two computers have an agent with the same id. Its page was opened on the first one and the app is on the second one by the
// time of the press: Delete reaches the first one alone (D-151).
export async function agentOfTwoSteps({ computers, first, second }: TwoComputers): Promise<void> {
  const agentsOf = (id: string) => {
    const link = computers.linkOf(id);
    check(link !== null, "a computer has no pairing");
    return createAgentsClient(link.transport);
  };
  const [here, there] = [agentsOf(first), agentsOf(second)];
  const twin = { name: "Phone twin", description: "On both computers.", template: null, harness: null, model: null, level: null };
  const made = await here.create(twin, requestId());
  check((await there.create(twin, requestId())).id === made.id, "the two computers gave the agent another id");

  await computers.open(first);
  const opened = agentsOf(first);
  await computers.open(second);
  check(computers.snapshot().current === second, "the app did not turn to the second computer");
  await opened.remove(made.id, requestId());
  const isOn = async (agents: typeof here) => (await agents.roster()).some((bot) => bot.id === made.id);
  const left = { first: await isOn(here), second: await isOn(there) };
  check(!left.first, "the agent of the first computer is still there");
  check(left.second, "Delete on the first computer reached the agent of the second one");
  milestone("agent_of_two", { id: made.id, ...left });
}
