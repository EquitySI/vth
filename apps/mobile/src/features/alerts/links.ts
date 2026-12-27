/**
 * The link table of Spec 30 section 14.9. An alert's `link` is the PC address of the screen that
 * shows its object; this maps it to the app's route, and nothing else. A link the app has no
 * route for (a run, the paper session) returns `null`, and the alert says "Open this on the PC".
 */
export interface AppRoute {
  pathname: string;
  params?: Record<string, string>;
}

/** What an alert, a reply or a row says when the app has no route for a link. */
export const OPEN_ON_PC = "Open this on the PC";

// One value: no slash, query mark, hash, ampersand or white space.
const ACCOUNT = /^\/(?:connectors|live\/accounts|live)\?account=([^/?#&\s]+)$/;

function decoded(value: string): string | null {
  try {
    const text = decodeURIComponent(value);
    return text.length > 0 && !/\s/.test(text) ? text : null;
  } catch {
    return null;
  }
}

export function appRouteOf(link: string): AppRoute | null {
  if (link === "/") {
    // The router has no path for "index": the Feed is the group itself.
    return { pathname: "/(tabs)" };
  }
  if (link === "/bots/schedules") {
    return { pathname: "/(tabs)/agents/schedules" };
  }
  const account = ACCOUNT.exec(link)?.[1];
  const key = account === undefined ? null : decoded(account);
  return key === null ? null : { pathname: "/(tabs)/live", params: { account: key } };
}
