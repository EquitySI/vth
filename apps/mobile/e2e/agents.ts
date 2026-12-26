// The agents: a chat with one, and what a phone may set up of them (Spec 30 section 4.1, D-150).
import { argv } from "../src/api/argv";
import { unwrap } from "../src/api/errors";
import type { CliEvent, Envelope } from "../src/api/transport";
import type { BotsList, ChatSession, SchedulesList, SendResult } from "../src/api/types";
import { check, expectRefused, milestone, type Phone } from "./client";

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

  // Setting up an agent (Spec 30 section 4.1, D-150): made, renamed and put in the trash.
  interface AgentInfo {
    id: string;
    name: string;
  }
  const made = unwrap(
    (await transport.run(["bots", "create", "--name", "Phone helper"])) as Envelope<AgentInfo>
  );
  milestone("bots: create ok", { id: made.id });
  const renamed = unwrap(
    (await transport.run([
      "bots",
      "edit",
      "--name",
      "Phone scout",
      "--",
      made.id,
    ])) as Envelope<AgentInfo>
  );
  check(renamed.id === made.id && renamed.name === "Phone scout", "bots edit kept the old name");
  milestone("bots: edit ok", { id: renamed.id });
  const purge = await expectRefused(transport, ["bots", "delete", "--purge", "--", made.id]);
  check(purge.status === 403 && purge.details.reason === "option", "--purge was not refused");
  milestone("bots: purge refused (403)", { status: purge.status, kind: purge.kind });
  const deleted = unwrap(
    (await transport.run(["bots", "delete", "--", made.id])) as Envelope<{
      purged: boolean;
      trash: string | null;
    }>
  );
  check(!deleted.purged && deleted.trash !== null, "bots delete did not use the trash");
  const botsLeft = unwrap((await transport.run(argv.botsList())) as Envelope<BotsList>);
  check(!botsLeft.items.some((bot) => bot.id === made.id), "the deleted agent is still listed");
  milestone("bots: delete ok", { id: made.id });
  const enable = await expectRefused(transport, ["connectors", "enable", "--", "fake:main"]);
  milestone("connectors: enable refused (403)", { status: enable.status, kind: enable.kind });

  const schedulesEnvelope = (await transport.run(
    argv.schedulesList(e2eBot)
  )) as Envelope<SchedulesList>;
  const schedulesData = unwrap(schedulesEnvelope);
  check(
    Array.isArray(schedulesData.items),
    "bots schedules list returned an unexpected shape"
  );
  milestone("schedules: list ok", { bot: e2eBot, total: schedulesData.total });

  const soul = "- An agent of the phone run.\n";
  const written = unwrap(
    (await transport.run(["bots", "soul", "set", "--", e2eBot, "-"], { stdin: soul })) as Envelope<{
      sha256: string;
    }>
  );
  const read = unwrap(
    (await transport.run(["bots", "soul", "show", "--", e2eBot])) as Envelope<{
      text: string;
      sha256: string;
    }>
  );
  check(read.text === soul && read.sha256 === written.sha256, "the soul is not the one that was sent");
  milestone("soul: set ok", { bot: e2eBot });

  const every = ["--every", "1h"];
  const preview = unwrap(
    (await transport.run(["bots", "schedules", "preview", ...every, "--count", "3"])) as Envelope<{
      next_runs: unknown[];
    }>
  );
  check(preview.next_runs.length === 3, "bots schedules preview did not give 3 times");
  milestone("schedules: preview ok", { runs: preview.next_runs.length });

  const add = ["bots", "schedules", "add", "--name", "Phone scan", "--paused", ...every];
  const task = { stdin: "- Look at the market.\n" };
  const added = unwrap(
    (await transport.run([...add, "--", e2eBot, "-"], {
      ...task,
      requestId: "e2e-schedule-add",
    })) as Envelope<{ id: string }>
  );
  const schedulesAfter = unwrap(
    (await transport.run(argv.schedulesList(e2eBot))) as Envelope<SchedulesList>
  );
  check(schedulesAfter.total === schedulesData.total + 1, "the added schedule is not in the list");
  milestone("schedules: add ok", { bot: e2eBot, id: added.id });

  const command = await expectRefused(
    transport,
    [...add, "--command", "login", "--", e2eBot, "-"],
    task
  );
  check(command.details.reason === "option", "--command was refused differently");
  milestone("schedules: command refused (403)", { status: command.status, kind: command.kind });
  const removal = await expectRefused(transport, [
    "bots",
    "schedules",
    "delete",
    "--",
    e2eBot,
    added.id,
  ]);
  milestone("schedules: delete refused (403)", { status: removal.status, kind: removal.kind });
}
