// The alerts, and Activity, which shows them beside what an agent waits for.
import { argv } from "../src/api/argv";
import { unwrap } from "../src/api/errors";
import { requestId } from "../src/api/requestId";
import type { Envelope } from "../src/api/transport";
import type { ActivityListResult, AlertsList, AlertsReadResult } from "../src/api/types";
import type { AgentEvent } from "../src/design/contract/activity";
import { appRouteOf } from "../src/features/alerts/links";
import { createActivityClient } from "../src/screens/activity/client";
import { check, expectRefused, milestone, type Phone } from "./client";

/** The id of the newest alert: the one of the halt. */
export async function alertSteps({ transport }: Phone, haltKey: string): Promise<string> {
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
  check(newest.link === `/live/accounts?account=${haltKey}`, "the halt alert has another link");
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
      route.pathname === "/(tabs)/live" &&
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
  return newest.id;
}

export async function activitySteps({ transport }: Phone, newestAlert: string): Promise<void> {
  // Activity (Spec 30 section 14.14): the alerts, read by now, and the one command of an agent that
  // waits for the person, which the script had refused before the server started.
  const activity = createActivityClient(transport);
  const found = await activity.list();
  check(!found.alertsOnly, "activity list was not answered");
  const asked = found.items.find((item): item is AgentEvent => item.type === "agent" && item.kind === "confirm");
  check(asked !== undefined && !asked.read, "activity list has no unread event of the agent");
  check(
    found.items.some((item) => item.id === newestAlert && item.read),
    "activity list does not show the alert that was marked read"
  );
  // The app names an agent's question in its own words; the command it is about is in the computer's answer alone.
  const answer = unwrap(
    (await transport.run(argv.activityList({ limit: 50 }))) as Envelope<ActivityListResult>
  );
  const event = answer.items.find((item) => item.id === asked.id);
  milestone("activity: list ok", {
    id: asked.id,
    agent: asked.agent_id,
    title: asked.title,
    details: event?.details,
  });
  await activity.readThrough([newestAlert, asked.id], requestId());
  const after = await activity.list();
  check(after.items.find((item) => item.id === asked.id)?.read === true, "the event is unread");
  milestone("activity: read ok", { marked: found.unread - after.unread, unread: after.unread });
}
