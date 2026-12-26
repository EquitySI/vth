// The Feed and the list of chats, read with the app's own API as their screens read them (Spec 30 section 6.10.2).
import { argv } from "../src/api/argv";
import { chatListOf, createChatsApi } from "../src/api/chats";
import { unwrap } from "../src/api/errors";
import { createLiveApi } from "../src/api/live";
import type { Envelope } from "../src/api/transport";
import type { ConnectorAccounts } from "../src/api/types";
import { CARD_ROWS } from "../src/screens/feed/feed";
import { check, milestone, type Phone } from "./client";

export async function feedStep({ transport }: Phone, bot: string | undefined): Promise<void> {
  const api = createChatsApi(transport);
  const [sessions, agents, alerts, accounts] = await Promise.all([
    api.sessions(),
    api.agents(),
    api.unread(CARD_ROWS),
    createLiveApi(transport, "e2e").states(),
  ]);

  const rawAccounts = unwrap(
    (await transport.run(argv.connectorsAccounts())) as Envelope<ConnectorAccounts>
  ).accounts;
  check(
    accounts.map((account) => account.key).join() === rawAccounts.map((account) => account.key).join(),
    "the Feed's accounts differ from connectors accounts"
  );
  check(
    accounts.every((account) => ["live", "ready", "halted", "needs_auth"].includes(account.status)),
    "the Feed gave an account a status it does not have"
  );

  // The script held a turn open before the server started and let it finish: its chat reads as done.
  const chats = chatListOf(sessions, agents, { id: "e2e", name: "E2E" });
  check(chats.items.length >= 1, "the Feed has no chat");
  check(chats.states, "this PC does not say what its chats are doing");
  check(
    chats.items.every((chat) => chat.state === "done"),
    "a chat of a finished turn does not read as done"
  );

  const chief = agents.items.find((agent) => agent.kind === "father");
  check(chief !== undefined, "the Feed's agents have no chief");
  check(bot === undefined || agents.items.some((agent) => agent.id === bot), `the Feed does not list ${bot}`);

  check(alerts.items.length >= 1 && alerts.items.length <= CARD_ROWS, "the Alerts card has no or too many rows");
  check(
    alerts.items.every((alert) => !alert.read) && alerts.items.some((alert) => alert.kind === "run_finished"),
    "the Alerts card does not hold the unread alert of the backtest"
  );
  milestone("feed", {
    accounts: accounts.length,
    agents: agents.items.length,
    alerts: alerts.unread,
    chats: chats.items.length,
  });
}
