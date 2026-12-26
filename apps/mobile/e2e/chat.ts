// The chat: a reply and the search that finds it, a cancelled one, one whose connection drops, Home that starts again, and one
// that only the revoke stops.
import { argv } from "../src/api/argv";
import { RemoteError, unwrap } from "../src/api/errors";
import { createHttpTransport } from "../src/api/http";
import type { Target } from "../src/api/pairing";
import type { CliEvent, Envelope, Transport } from "../src/api/transport";
import type { ChatSession, HarnessInfo, SendResult } from "../src/api/types";
import { createChatsApi } from "../src/api/chats";
import { ApiError } from "../src/design/contract/common";
import { createChatClient } from "../src/screens/chat/client";
import { startChat } from "../src/screens/chat/newChat";
import { initialTurn, reduce } from "../src/screens/chat/reducer";
import { transcriptOf } from "../src/screens/chat/rows";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { check, delay, milestone, pairDevice, readSignal, type Phone } from "./client";
import { typedCode } from "./pair";

interface ChatStreamResult {
  envelope: Envelope;
  events: CliEvent[];
  deltas: string[];
  callId: string | null;
}

function waitForEvent(
  events: CliEvent[],
  predicate: (event: CliEvent) => boolean,
  timeoutMs = 15000
): Promise<CliEvent> {
  const existing = events.find(predicate);
  if (existing) {
    return Promise.resolve(existing);
  }
  return new Promise((resolve, reject) => {
    const started = Date.now();
    const timer = setInterval(() => {
      const match = events.find(predicate);
      if (match) {
        clearInterval(timer);
        resolve(match);
      } else if (Date.now() - started > timeoutMs) {
        clearInterval(timer);
        reject(new Error("timed out waiting for a stream event"));
      }
    }, 10);
  });
}

async function sendChat(
  transport: Transport,
  text: string,
  harness: string
): Promise<ChatStreamResult> {
  const events: CliEvent[] = [];
  const deltas: string[] = [];
  const handle = transport.stream(argv.chatSendNew(text, { harness }), (event) => {
    events.push(event);
    if (event.event === "delta" && typeof event.text === "string") {
      deltas.push(event.text);
    }
  });
  const callId = await handle.callId;
  const envelope = await handle.done;
  return { envelope, events, deltas, callId };
}

interface SlowChat {
  events: CliEvent[];
  deltas: string[];
  callId: Promise<string | null>;
  done: Promise<Envelope>;
  cancel(): Promise<void>;
  waitForFirstDelta(): Promise<void>;
}

function startSlowChat(transport: Transport, text: string, harness: string): SlowChat {
  const events: CliEvent[] = [];
  const deltas: string[] = [];
  const handle = transport.stream(argv.chatSendNew(text, { harness }), (event) => {
    events.push(event);
    if (event.event === "delta" && typeof event.text === "string") {
      deltas.push(event.text);
    }
  });
  return {
    events,
    deltas,
    callId: handle.callId,
    done: handle.done,
    cancel: () => handle.cancel(),
    waitForFirstDelta: async () => {
      await waitForEvent(events, (event) => event.event === "delta");
    },
  };
}

interface DetachedChat extends SlowChat {
  /** Drops the connection the way a phone that loses its network does: no cancel route. */
  drop(): void;
  /** The highest `seq` received so far (Spec 30 section 11.4). */
  lastSeq(): number;
}

/** A `chat send` stream; the app's transport starts it detached (Spec 30 section 11.2). */
function startDetachedChat(transport: Transport, text: string, harness: string): DetachedChat {
  const controller = new AbortController();
  const events: CliEvent[] = [];
  const deltas: string[] = [];
  const handle = transport.stream(
    argv.chatSendNew(text, { harness }),
    (event) => {
      events.push(event);
      if (event.event === "delta" && typeof event.text === "string") {
        deltas.push(event.text);
      }
    },
    { signal: controller.signal }
  );
  handle.done.catch(() => undefined);
  return {
    events,
    deltas,
    callId: handle.callId,
    done: handle.done,
    cancel: () => handle.cancel(),
    waitForFirstDelta: async () => {
      await waitForEvent(events, (event) => event.event === "delta");
    },
    drop: () => controller.abort(),
    lastSeq: () =>
      events.reduce((max, event) => (typeof event.seq === "number" && event.seq > max ? event.seq : max), 0),
  };
}

/**
 * Cancels a call with the route the app's StreamHandle.cancel() uses, but without aborting the
 * local response, so the stream's `cancelled` and `error` events can be observed.
 */
async function cancelCall(
  target: Target,
  token: string,
  callId: string
): Promise<{ call_id: string; cancelled: boolean }> {
  const base = `${target.scheme}://${target.host}:${target.port}`;
  const response = await fetch(`${base}/api/v1/cli/${callId}/cancel`, {
    method: "POST",
    headers: {
      authorization: `Bearer ${token}`,
      "content-type": "application/json",
    },
    body: "{}",
    redirect: "error",
  });
  if (!response.ok) {
    throw new Error(`cancel returned HTTP ${response.status}`);
  }
  return (await response.json()) as { call_id: string; cancelled: boolean };
}

export async function chatStep({ transport, chatText }: Phone): Promise<void> {
  // The harness list as the model sheet reads it (Spec 30 §6.10.9): every harness with its readiness.
  const client = createChatClient(transport);
  const harnesses = await client.harnesses();
  const ready = harnesses.filter((harness) => harness.state === "ready").map((harness) => harness.id);
  check(ready.includes("claude"), "the fake claude harness is not ready");
  milestone("chat: harnesses list ok", { total: harnesses.length, ready });

  const chat = await sendChat(transport, chatText, "claude");
  check(chat.callId !== null, "chat send had no call id");
  check(chat.envelope.ok, "chat send failed");
  check(chat.envelope.schema === "vt.chat.send.v1", "chat send returned another schema");
  check(chat.deltas.length >= 1, "chat send streamed no delta");
  check(
    chat.events.some((event) => event.event === "result"),
    "chat send streamed no result event"
  );
  milestone("chat", {
    call_id: chat.callId,
    deltas: chat.deltas.length,
    schema: chat.envelope.schema,
  });

  // The sessions list as the phone's chat tab reads it: `data.items` holds the new session.
  const sentSession = (unwrap(chat.envelope) as SendResult).session?.id;
  check(typeof sentSession === "string", "chat send returned no session id");
  const sessionsList = unwrap(
    (await transport.run(argv.chatSessionsList(100))) as Envelope<{ items?: unknown }>
  );
  check(Array.isArray(sessionsList.items), "chat sessions list returned no data.items array");
  check(
    (sessionsList.items as ChatSession[]).some((s) => s.id === sentSession),
    "chat sessions list does not hold the sent session"
  );
  milestone("chat: sessions list ok", {
    total: sessionsList.items.length,
    session_id: sentSession,
  });

  // After a good turn the harness row carries it, so the phone can show readiness.
  const { items: after } = unwrap((await transport.run(argv.chatHarnessesList())) as Envelope<{ items: HarnessInfo[] }>);
  const lastTurn = after.find((h) => h.name === "claude")?.last_turn;
  check(lastTurn?.ok === true, "the claude harness row has no good last_turn after the send");
  milestone("chat: harness last_turn ok", { ok: lastTurn.ok, code: lastTurn.code });

  // The open chat: its messages, and that nothing runs in it any more.
  const chatNow = await client.open(sentSession);
  check(
    chatNow.messages.map((message) => message.role).join() === "user,assistant",
    "the open chat does not hold the question and the answer"
  );
  check(!(await client.working(sentSession)), "a chat whose turn is over reads as working");

  // The sheet that switches the chat finds it by a word of a message.
  const hits = await client.search(chatText);
  const hit = hits.find((found) => found.session_id === sentSession);
  check(hit !== undefined, "the search through the messages did not find the chat");
  check(hit.snippet.includes(chatText), "the hit does not show the line with the words");
  check(new Set(hits.map((found) => found.session_id)).size === hits.length, "the search gave a chat twice");
  check((await client.search(`${chatText} nowhere`)).length === 0, "the search found words nobody wrote");
  milestone("chat_search", { session_id: sentSession, hits: hits.length });
}

/** A new chat with a chosen harness, model and level, the way New chat makes it: one call, and one chat after it. */
export async function newChatStep({ transport, chatText }: Phone): Promise<void> {
  const api = createChatsApi(transport);
  const claude = (await api.harnesses()).find((harness) => harness.id === "claude");
  check(claude?.state === "ready", "New chat does not offer the fake claude harness");
  // A model that is not the one a chat gets when none is named, so the answer shows that the choice arrived.
  const model = (await api.models(claude)).find((entry) => !entry.isDefault && entry.levels.includes("high"));
  check(model !== undefined, "the model sheet has no second model with a level");

  const before = await api.sessions();
  const text = `${chatText} chosen`;
  const reply = await startChat(transport, text, { harness: claude.id, model: model.id, reasoning: "high" });
  check(reply.session !== "", "New chat was not told which chat it made");
  const result = await reply.result;
  check(result.message.content.includes(text), "the reply of the new chat is another one");

  const after = await api.sessions();
  const made = after.filter((session) => !before.some((known) => known.id === session.id));
  check(made.length === 1 && made[0].id === reply.session, `one message made ${made.length} chats`);
  const { harness, model: chosen, reasoning } = made[0];
  check(
    harness === claude.id && chosen === model.id && reasoning === "high",
    `the new chat answers with ${harness}, ${chosen}, ${reasoning}`
  );
  milestone("chat_new", { session_id: reply.session, harness, model: chosen, reasoning });
}

export async function cancelSteps({ target, pairing, transport, slowText }: Phone): Promise<void> {
  const slow = startSlowChat(transport, slowText, "claude");
  await slow.waitForFirstDelta();
  const slowCallId = await slow.callId;
  check(slowCallId !== null, "the slow stream had no call id");
  const cancelled = await cancelCall(target, pairing.token, slowCallId);
  check(cancelled.call_id === slowCallId, "cancel answered for another call");
  check(cancelled.cancelled, "the owning device could not cancel its call");
  const slowEnvelope = await slow.done;
  const slowEvents = slow.events.map((event) => event.event);
  check(slowEvents.includes("cancelled"), "the cancelled stream has no cancelled event");
  check(slowEvents[slowEvents.length - 1] === "error", "the cancelled stream did not end with error");
  check(
    !slowEnvelope.ok && slowEnvelope.error?.code === "CANCELLED",
    "the cancelled stream returned another final envelope"
  );
  milestone("chat_cancel", {
    call_id: slowCallId,
    events: slowEvents,
    code: slowEnvelope.error?.code ?? null,
  });

  const handled = startSlowChat(transport, `${slowText} handled`, "claude");
  await handled.waitForFirstDelta();
  await handled.cancel();
  let handledOutcome = "resolved";
  try {
    const envelope = await handled.done;
    handledOutcome = envelope.ok ? "ok" : String(envelope.error?.code ?? "error");
  } catch (error) {
    handledOutcome = error instanceof RemoteError ? error.kind : "error";
  }
  // Spec 30 §6.3: cancel() posts the cancel route once the call id is known and then aborts the
  // local response, so the app's own handle ends with ABORTED. The server's cancelled and
  // CANCELLED events are observed above through the same route without aborting the response.
  check(
    handledOutcome === "ABORTED",
    `StreamHandle.cancel() ended with ${handledOutcome}, expected ABORTED`
  );
  milestone("chat_cancel_handle", { outcome: handledOutcome });
}

export async function detachedStep({ home, target, transport, deviceName, platform, slowText }: Phone): Promise<void> {
  // Detached chat (Spec 30 section 11): the connection drops after the first delta, the turn keeps
  // running on the PC, another device cannot see it, and a re-attach with the last seq replays the
  // rest and ends with the result.
  const detached = startDetachedChat(transport, `${slowText} gate`, "claude");
  await detached.waitForFirstDelta();
  const detachedId = await detached.callId;
  check(detachedId !== null, "the detached stream had no call id");
  check(detached.events[0]?.detached === true, "the chat send stream did not start detached");
  const lastSeq = detached.lastSeq();
  check(lastSeq >= 1, "the detached stream carries no seq");
  detached.drop();
  let dropOutcome = "resolved";
  try {
    await detached.done;
  } catch (error) {
    dropOutcome = error instanceof RemoteError ? error.kind : "error";
  }
  check(dropOutcome === "ABORTED", `dropping the connection ended with ${dropOutcome}`);
  await delay(500);

  milestone("need_code");
  const secondCode = typedCode(await readSignal());
  const second = await pairDevice(target, secondCode, `${deviceName} 2`, platform);
  const secondTransport = createHttpTransport({
    baseUrl: `${target.scheme}://${target.host}:${target.port}`,
    getToken: () => second.pairing.token,
  });
  let otherError: RemoteError | null = null;
  try {
    await secondTransport.attach!(detachedId, 0, () => undefined).done;
  } catch (error) {
    if (error instanceof RemoteError) {
      otherError = error;
    } else {
      throw error;
    }
  }
  check(otherError !== null, "another device attached to the call");
  check(otherError.kind === "CALL_NOT_FOUND", `another device got ${otherError.kind}`);
  check(otherError.status === 404, `another device got status ${otherError.status}`);

  const replay: CliEvent[] = [];
  const attachHandle = transport.attach!(detachedId, lastSeq, (event) => {
    replay.push(event);
  });
  const attachedEvent = await waitForEvent(replay, (event) => event.event === "attached");
  check(attachedEvent.running === true, "the detached call stopped while nobody was attached");
  check(attachedEvent.last === lastSeq, "the PC buffered events after the drop with nobody attached");
  writeFileSync(join(home, "e2e-gate"), "");
  const detachedEnvelope = await attachHandle.done;
  check(detachedEnvelope.ok, "the re-attached call did not finish ok");
  const replayedSeqs = replay.filter((e) => typeof e.seq === "number").map((e) => e.seq as number);
  check(
    replayedSeqs.every((seq, index) => seq === lastSeq + 1 + index),
    `the replay is not numbered from ${lastSeq + 1} without gaps`
  );
  const replayedText = replay
    .filter((e) => e.event === "delta" && typeof e.text === "string")
    .map((e) => e.text as string)
    .join("");
  const finalText = (unwrap(detachedEnvelope) as SendResult).message.content;
  check(
    detached.deltas.join("") + replayedText === finalText,
    "the text before the drop and the replayed text are not the whole reply"
  );
  milestone("chat_detached", {
    call_id: detachedId,
    after: lastSeq,
    replayed: replayedSeqs.length,
    other_device: otherError.kind,
  });
}

/** Renew Home, as the menu of the Home chat sends it: once for the Home that was open, and refused when it is no longer it. */
export async function homeStep({ transport }: Phone, bot: string): Promise<void> {
  const client = createChatClient(transport);
  const { session: home } = unwrap(
    (await transport.run(["chat", "sessions", "home", "--bot", bot])) as Envelope<{ session: ChatSession }>
  );
  const renewed = await client.renewHome(bot, home.id);
  check(renewed.home && renewed.id !== home.id, "Renew Home did not start another Home");
  let refused: string | null = null;
  try {
    await client.renewHome(bot, home.id);
  } catch (error) {
    refused = error instanceof ApiError ? error.view.code : String(error);
  }
  check(refused === "BOT_CONFLICT", `a second renewal of the same Home ended with ${refused}`);
  const homes = (await client.sessions()).filter((session) => session.bot_id === bot && session.home);
  check(homes.length === 1 && homes[0].id === renewed.id, "the agent has another Home than the renewed one");
  milestone("chat_home", { previous: home.id, home: renewed.id, second: refused });
}

/** The id of the call it leaves running. */
export async function heldStep({ transport, slowText }: Phone): Promise<string> {
  // A detached call with nobody attached that only the revoke can stop (Spec 30 section 11.7). Before it waits, the agent
  // thinks and runs a tool: the rows the open chat draws of that, in words, with no command and no path of the PC.
  const text = `${slowText} hold`;
  const held = startDetachedChat(transport, text, "claude");
  await held.waitForFirstDelta();
  const heldId = await held.callId;
  check(heldId !== null, "the held stream had no call id");
  const turn = held.events.reduce((before, event) => reduce(before, event), initialTurn(null));
  check(turn.sessionId !== null, "the held stream did not name its chat");
  const rows = transcriptOf({
    messages: [],
    stored: [],
    turns: [{ id: "held", text, after: null, turn, end: null }],
    author: { id: "claude", name: "Claude" },
    bots: [],
  });
  const thought = rows.find((row) => row.kind === "reasoning");
  const tool = rows.find((row) => row.kind === "tool");
  check(thought?.kind === "reasoning" && thought.text.includes("BTC/USDT"), "the held turn has no thought");
  check(tool?.kind === "tool" && tool.title === "Ran a command" && tool.status === "done", "the held turn has no tool row");
  check(!/\/home\/|--limit/.test(JSON.stringify(rows)), "a row of the held turn shows a path or a command of the PC");
  check(await createChatClient(transport).working(turn.sessionId), "a chat whose turn runs does not read as working");
  held.drop();
  milestone("chat_held", { call_id: heldId, rows: rows.map((row) => row.kind) });
  return heldId;
}
