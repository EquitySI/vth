// Mobile E2E runner (Spec 30 section 8.3).
//
// Started by `scripts/mobile_e2e.py` with `node --import ./e2e/register.mjs ./e2e/runner.ts`.
// It talks to a real remote server through the app's own API modules: it pairs with the address
// from the PC's link and the typed code, as the Pair screen does. It prints one JSON milestone per
// step on stdout, and waits on stdin for a second code and for the orchestrator to revoke the
// device. The token and the pairing code never appear in a milestone or in the runner's stderr.
import { argv } from "../src/api/argv";
import { createHomeApi, HOME_RUNS } from "../src/api/home";
import { createHttpTransport } from "../src/api/http";
import { createLiveApi } from "../src/api/live";
import { RemoteError, unwrap } from "../src/api/errors";
import type { CliEvent, Envelope, RunOptions, Transport } from "../src/api/transport";
import type {
  AlertsList,
  AlertsReadResult,
  BotsList,
  ChatSession,
  ConnectorAccounts,
  SchedulesList,
  SendResult,
} from "../src/api/types";
import {
  formatCodeInput,
  normalizeCrockfordCode,
  parseAddress,
  parsePairLink,
} from "../src/features/pair/link";
import { harnessItems, isReady, pickHarness } from "../src/features/chat/harness";
import { appRouteOf } from "../src/features/alerts/links";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import {
  cancelCall,
  checkAudit,
  delay,
  expectForbidden,
  listRuns,
  milestone,
  pairDevice,
  requiredEnv,
  sendChat,
  startDetachedChat,
  readSignal,
  startSlowChat,
  targetFromArgs,
  waitForEvent,
  whoAmI,
} from "./client";

function check(condition: unknown, message: string): asserts condition {
  if (!condition) {
    throw new Error(message);
  }
}

/** The error of a command the PC's scope must refuse; a command that goes through is a failure. */
async function expectRefused(
  transport: Transport,
  args: string[],
  options?: RunOptions
): Promise<RemoteError> {
  try {
    await transport.run(args, options);
  } catch (error) {
    if (error instanceof RemoteError) {
      return error;
    }
    throw error;
  }
  throw new Error(`${args.slice(0, 2).join(" ")} was not refused`);
}

/** The code as the person types it and as the Pair screen then sends it. */
function typedCode(code: string): string {
  const sent = normalizeCrockfordCode(formatCodeInput(code.toLowerCase().replace("-", "")));
  check(sent !== null, "the pairing code does not normalize");
  return sent;
}

function argValue(name: string): string {
  const index = process.argv.indexOf(name);
  if (index < 0 || index + 1 >= process.argv.length) {
    throw new Error(`missing ${name}`);
  }
  return process.argv[index + 1];
}

async function main(): Promise<void> {
  const home = argValue("--home");
  const server = targetFromArgs(argValue("--host"), argValue("--port"));
  const address = parseAddress(requiredEnv("VT_E2E_PAIR_LINK"));
  check(address.ok, "the app refused the link the PC shows");
  const { scheme, host, port } = address.target;
  check(scheme === "http", "the link of a plain server is not HTTP");
  check(host === server.host && port === server.port, "the link has another address");
  const target = { scheme, host, port };
  const code = requiredEnv("VT_E2E_PAIR_CODE");
  const chatText = requiredEnv("VT_E2E_CHAT_TEXT");
  const slowText = requiredEnv("VT_E2E_SLOW_TEXT");
  const deviceName = requiredEnv("VT_E2E_DEVICE_NAME");
  const platform = requiredEnv("VT_E2E_PLATFORM") === "ios" ? "ios" : "android";

  const { pairing, response } = await pairDevice(target, typedCode(code), deviceName, platform);
  milestone("paired", {
    device_id: response.device_id,
    server: response.server.name,
    version: response.server.version,
    home_label: response.server.home_label,
  });

  const me = await whoAmI(pairing);
  check(me.device_id === pairing.deviceId, "me returned another device");
  check(me.scope === "mobile", "me returned another scope");
  check(me.name === deviceName, "me returned another device name");
  milestone("me", { device_id: me.device_id, platform: me.platform, scope: me.scope });

  if (process.env.VT_E2E_WITH_LINK === "1") {
    const appLink = requiredEnv("VT_E2E_APP_LINK");
    const serverName = requiredEnv("VT_E2E_SERVER_NAME");
    const parsed = parsePairLink(appLink);
    check(parsed !== null, "the app link parser refused the app link");
    check(parsed.host === target.host, "the app link has another host");
    check(parsed.port === target.port, "the app link has another port");
    check(parsed.name === serverName, "the app link has another server name");
    check(parsed.fp === undefined, "a plain HTTP app link must not carry a fingerprint");
    const page = await fetch(requiredEnv("VT_E2E_PAIR_LINK"), { redirect: "error" });
    check(page.status === 200, `the pair page answered ${page.status}`);
    const html = await page.text();
    check(html.includes(`href="${appLink}"`), "the pair page does not open the app link");
    check(!html.includes(code) && !html.includes(typedCode(code)), "the pair page holds the code");
    milestone("pair_link", { host: parsed.host, port: parsed.port, name: parsed.name });
  }

  const transport: Transport = createHttpTransport({
    baseUrl: `${target.scheme}://${target.host}:${target.port}`,
    getToken: () => pairing.token,
  });

  const page = await listRuns(transport);
  check(page.total >= 1, "runs list is empty; the backtest step did not store a run");
  check(page.items.length >= 1, "runs list returned no items");
  milestone("runs", { total: page.total, items: page.items.length, first: page.items[0].id });

  // Home's three sources as the phone reads them (Spec 30 section 6.10.2), with the app's own API: the live accounts,
  // paper, and the five latest runs, which hold the run the backtest step stored.
  const homeApi = createHomeApi(transport);
  const homeLive = await homeApi.live();
  const rawAccounts = unwrap(
    (await transport.run(argv.connectorsAccounts())) as Envelope<ConnectorAccounts>
  ).accounts;
  check(
    homeLive.map((account) => account.key).join() === rawAccounts.map((account) => account.key).join(),
    "Home's live accounts differ from connectors accounts"
  );
  check(
    homeLive.every((account) => ["live", "ready", "halted", "needs_auth"].includes(account.status)),
    "Home gave an account a status it does not have"
  );
  const homePaper = await homeApi.paper();
  check(
    ["none", "running", "paused", "stopped"].includes(homePaper.state),
    "Home's paper has a state it does not have"
  );
  const homeRuns = await homeApi.recentRuns();
  check(homeRuns.length >= 1 && homeRuns.length <= HOME_RUNS, "Home's latest runs are not one to five");
  check(
    homeRuns.some((run) => run.id === page.items[0].id),
    "Home's latest runs do not hold the run the backtest step stored"
  );
  milestone("home", {
    accounts: homeLive.length,
    paper: homePaper.state,
    runs: homeRuns.length,
    first: homeRuns[0].id,
  });

  // The harness list as the phone's picker reads it (Spec 30 §6.10.9): `data.items`, every
  // harness with its readiness, and the fake `claude` is the one the choice rule picks.
  const harnesses = harnessItems(unwrap(await transport.run(argv.chatHarnessesList())));
  check(harnesses.length >= 1, "chat harnesses list returned no data.items");
  check(
    harnesses.every((h) => "login_hint" in h && "last_turn" in h),
    "a harness row has no login_hint or last_turn"
  );
  const claude = harnesses.find((h) => h.name === "claude");
  check(claude !== undefined && isReady(claude), "the fake claude harness is not ready");
  check(pickHarness(harnesses, "claude") === "claude", "the choice rule did not keep claude");
  milestone("chat: harnesses list ok", {
    total: harnesses.length,
    ready: harnesses.filter(isReady).map((h) => h.name),
  });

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
  const after = harnessItems(unwrap(await transport.run(argv.chatHarnessesList())));
  const lastTurn = after.find((h) => h.name === "claude")?.last_turn;
  check(lastTurn?.ok === true, "the claude harness row has no good last_turn after the send");
  milestone("chat: harness last_turn ok", { ok: lastTurn.ok, code: lastTurn.code });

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

  const forbidden = await expectForbidden(transport);
  check(forbidden.kind === "FORBIDDEN_COMMAND", "a forbidden command returned another error");
  check(forbidden.status === 403, "a forbidden command returned another status");
  check(forbidden.details.command === "backtest", "the refused command is wrong");
  check(forbidden.details.reason === "command", "the refusal reason is wrong");
  milestone("forbidden", {
    status: forbidden.status,
    kind: forbidden.kind,
    command: forbidden.details.command,
    reason: forbidden.details.reason,
  });

  // The Live tab (Spec 30 section 6.10, Spec 16 section 18.40) and the live halt (Spec 30 section 13.2), both through the
  // app's own `src/api/live.ts`: the reads of one account, then the halt of the fake account. The phone still cannot
  // resume, enable, disable, submit or cancel.
  const haltKey = process.env.VT_E2E_ACCOUNT;
  if (haltKey) {
    const live = createLiveApi(transport, deviceName);
    const heads = await live.accounts();
    const before = heads.find((account) => account.key === haltKey);
    check(before !== undefined, `connectors accounts does not list ${haltKey}`);
    check(before.halted === false, `${haltKey} is halted before the phone halts it`);

    // `connectors account KEY` and `connectors orders KEY` are the two reads of one Live card; the scope must allow both.
    const figures = await live.figures(before);
    check(figures.currency !== null, `${haltKey} has no currency in its snapshot`);
    check(figures.equity !== null, `${haltKey} has no equity in its snapshot`);
    check(figures.open_orders !== null && figures.positions !== null, `${haltKey} has no orders or positions`);
    milestone("live", {
      accounts: heads.length,
      key: haltKey,
      currency: figures.currency,
      open_orders: figures.open_orders,
      positions: figures.positions,
    });

    const answer = await live.halt(haltKey);
    check(answer.key === haltKey, "the halt answered another account");
    milestone("halt", { key: answer.key, halted: true });

    const after = (await live.accounts()).find((account) => account.key === haltKey);
    check(after?.halted === true, `connectors accounts does not show ${haltKey} halted`);

    const refused: string[] = [];
    for (const name of ["resume", "enable", "disable", "submit", "cancel"]) {
      const error = await expectRefused(transport, ["connectors", name, "--", haltKey]);
      check(error.kind === "FORBIDDEN_COMMAND", `connectors ${name} returned another error`);
      check(error.status === 403, `connectors ${name} returned another status`);
      check(error.details.command === `connectors ${name}`, `connectors ${name} was not named`);
      refused.push(error.details.command);
    }
    milestone("halt_refused", { commands: refused });

    // Alerts (Spec 30 sections 14.7 to 14.9): after the halt the PC holds two unread alerts, the
    // backtest's `run_finished` and the halt's `live_halted`. The runner reads them with the app's
    // own builders and link table, marks them read the way Mark all read does, and the phone's
    // scope still refuses `alerts read --before`.
    const alertsCall = async (query: { unread: boolean; limit: number; before?: string }) =>
      unwrap((await transport.run(argv.alertsList(query))) as Envelope<AlertsList>);

    const counts = await alertsCall({ unread: false, limit: 0 });
    check(counts.unread === 2, `alerts list --limit 0 counts ${counts.unread} unread, not 2`);
    check(counts.worst === "warning", `the worst unread alert is ${counts.worst}, not warning`);
    check(typeof counts.newest === "string", "alerts list --limit 0 names no newest alert");
    check(counts.items.length === 0, "alerts list --limit 0 returned items");
    milestone("alerts_count", { unread: counts.unread, worst: counts.worst, newest: counts.newest });

    const listing = await alertsCall({ unread: false, limit: 50 });
    const newest = listing.items[0];
    check(newest !== undefined, "alerts list returned no alert");
    check(newest.kind === "live_halted", `the newest alert is ${newest.kind}, not live_halted`);
    check(newest.ref === haltKey, "the halt alert is about another account");
    check(newest.link === `/connectors?account=${haltKey}`, "the halt alert has another link");
    check(newest.severity === "warning", "the halt of a sandbox account is not a warning");
    check(newest.read === false, "the halt alert is already read");
    check(
      listing.items.some((alert) => alert.kind === "run_finished" && !alert.read),
      "alerts list has no unread run_finished alert for the backtest"
    );
    check(newest.id === counts.newest, "the count and the list name another newest alert");
    const route = appRouteOf(newest.link);
    check(
      route !== null &&
        route.pathname === "/(tabs)/connectors" &&
        route.params?.account === haltKey,
      "the app's link table does not open the halted account"
    );
    milestone("alerts_list", {
      total: listing.total,
      first: newest.id,
      kind: newest.kind,
      ref: newest.ref,
      link: newest.link,
      route: route.pathname,
    });

    const marked = unwrap(
      (await transport.run(argv.alertsRead(newest.id, true))) as Envelope<AlertsReadResult>
    );
    check(marked.marked === 2, `alerts read --through marked ${marked.marked}, not 2`);
    check(marked.unread === 0 && marked.worst === null, "alerts read --through left an unread alert");
    const cleared = await alertsCall({ unread: false, limit: 0 });
    check(cleared.unread === 0 && cleared.worst === null, "the count is not 0 after Mark all read");
    milestone("alerts_read", {
      id: newest.id,
      marked: marked.marked,
      unread: cleared.unread,
      worst: cleared.worst,
    });

    const withBefore = await expectRefused(transport, [
      "alerts",
      "read",
      "--before",
      newest.id,
      "--",
      newest.id,
    ]);
    check(withBefore.kind === "FORBIDDEN_COMMAND", "alerts read --before returned another error");
    check(withBefore.status === 403, "alerts read --before returned another status");
    milestone("alerts_before_refused", {
      status: withBefore.status,
      kind: withBefore.kind,
      command: withBefore.details.command,
    });

    // Activity (Spec 30 section 14.14): the alerts, read by now, and the one command of an agent that
    // waits for the person, which the script had refused before the server started.
    interface ActivityItem {
      type: string;
      id: string;
      kind: string;
      agent_id: string | null;
      title: string;
      details: Record<string, string>;
      read: boolean;
    }
    interface Activity {
      unread: number;
      items: ActivityItem[];
    }
    const activity = async () =>
      unwrap((await transport.run(["activity", "list", "--limit", "50"])) as Envelope<Activity>);
    const found = await activity();
    const asked = found.items.find((item) => item.type === "agent" && item.kind === "confirm");
    check(asked !== undefined && !asked.read, "activity list has no unread event of the agent");
    check(
      found.items.some((item) => item.id === newest.id && item.read),
      "activity list does not show the alert that was marked read"
    );
    milestone("activity: list ok", {
      id: asked.id,
      agent: asked.agent_id,
      title: asked.title,
      details: asked.details,
    });
    const activityRead = unwrap(
      (await transport.run([
        "activity",
        "read",
        "--through",
        "--",
        newest.id,
        asked.id,
      ])) as Envelope<{ marked: number; unread: number }>
    );
    const activityAfter = await activity();
    check(activityAfter.items.find((item) => item.id === asked.id)?.read === true, "the event is unread");
    milestone("activity: read ok", { marked: activityRead.marked, unread: activityAfter.unread });
  }

  const e2eBot = process.env.VT_E2E_BOT;
  if (e2eBot) {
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

  const auditBefore = checkAudit(home, pairing.token, code, [chatText, slowText]);
  check(auditBefore.tokenAbsent, "the audit log holds the token");
  check(auditBefore.codeAbsent, "the audit log holds the pairing code");
  check(auditBefore.chatTextAbsent, "the audit log holds chat text");
  check(auditBefore.bearerAbsent, "the audit log holds an authorization header");
  check(auditBefore.storeTokenAbsent, "the remote store holds the token");
  check(auditBefore.lines >= 6, "the audit log has too few lines");
  milestone("audit", {
    lines: auditBefore.lines,
    token_absent: auditBefore.tokenAbsent,
    code_absent: auditBefore.codeAbsent,
    chat_text_absent: auditBefore.chatTextAbsent,
    bearer_absent: auditBefore.bearerAbsent,
    store_token_absent: auditBefore.storeTokenAbsent,
  });

  // A detached call with nobody attached that only the revoke can stop (Spec 30 section 11.7).
  const held = startDetachedChat(transport, `${slowText} hold`, "claude");
  await held.waitForFirstDelta();
  const heldId = await held.callId;
  check(heldId !== null, "the held stream had no call id");
  held.drop();
  milestone("chat_held", { call_id: heldId });

  milestone("ready", { device_id: pairing.deviceId });
  const signal = await readSignal();
  check(signal === "revoked", `unexpected revoke signal: ${signal}`);

  let unauthorized: RemoteError | null = null;
  try {
    await whoAmI(pairing);
  } catch (error) {
    if (error instanceof RemoteError) {
      unauthorized = error;
    } else {
      throw error;
    }
  }
  check(unauthorized !== null, "a revoked token was still accepted");
  check(unauthorized.kind === "UNAUTHORIZED", "a revoked token returned another error");
  check(unauthorized.status === 401, "a revoked token returned another status");
  let heldError: RemoteError | null = null;
  try {
    await transport.attach!(heldId, 0, () => undefined).done;
  } catch (error) {
    if (error instanceof RemoteError) {
      heldError = error;
    } else {
      throw error;
    }
  }
  check(heldError?.kind === "UNAUTHORIZED", "a revoked device could attach to its detached call");

  await delay(250);
  const auditAfter = checkAudit(home, pairing.token, code, [chatText, slowText]);
  check(auditAfter.tokenAbsent, "the audit log holds the token after revoke");
  check(auditAfter.codeAbsent, "the audit log holds the pairing code after revoke");
  check(auditAfter.chatTextAbsent, "the audit log holds chat text after revoke");
  check(auditAfter.bearerAbsent, "the audit log holds an authorization header after revoke");
  check(auditAfter.storeTokenAbsent, "the remote store holds the token after revoke");
  check(auditAfter.lines > auditBefore.lines, "the 401 request was not audited");
  milestone("revoked", { status: unauthorized.status, kind: unauthorized.kind });

  milestone("ok", { device_id: pairing.deviceId });
}

void main().then(
  () => {
    process.stdin.pause();
    process.stdin.destroy();
  },
  (error: unknown) => {
    const message = error instanceof Error ? error.message : String(error);
    milestone("failed", { error: message });
    process.exitCode = 1;
    process.stdin.pause();
    process.stdin.destroy();
  }
);
