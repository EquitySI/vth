/**
 * The link table of Spec 30 section 14.9. An alert's `link` is the PC address of the screen that
 * shows its object; this maps it to the app's route, and nothing else. A link the app has no
 * route for returns `null`, and the row says "Open this on the PC".
 *
 * `NEXT-37`, `NEXT-58` and `NEXT-52` share this signature.
 */
export interface AppRoute {
  pathname: string;
  params?: Record<string, string>;
}

// One path segment or value: no slash, query mark, hash, ampersand or white space.
const ID = "[^/?#&\\s]+";
const CONNECTORS = new RegExp(`^/connectors\\?account=(${ID})$`);
const RUN = new RegExp(`^/runs/(${ID})$`);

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
    // The router has no path for "index": Home is the group itself.
    return { pathname: "/(tabs)" };
  }
  if (link === "/paper") {
    return { pathname: "/(tabs)/paper" };
  }
  const account = CONNECTORS.exec(link);
  if (account) {
    const key = decoded(account[1]);
    return key === null ? null : { pathname: "/(tabs)/connectors", params: { account: key } };
  }
  const run = RUN.exec(link);
  if (run) {
    const id = decoded(run[1]);
    return id === null ? null : { pathname: "/(tabs)/runs/[id]", params: { id } };
  }
  return null;
}
